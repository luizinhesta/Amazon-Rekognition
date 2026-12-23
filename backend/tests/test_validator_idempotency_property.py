"""Propriedade 5: eventos S3 repetidos não duplicam análises.

**Validates: Requirements 3.2**

Usa stubs em memória de S3, DynamoDB e Rekognition injetados com
`set_clients`/`reset_clients`. O stub do DynamoDB reproduz o
`ConditionalCheckFailedException` (ClientError) que `common/ddb.py` interpreta.
"""
import os
import struct
from unittest import mock

from hypothesis import given, settings, strategies as st

from validator import handler

try:  # botocore é opcional nos testes
    from botocore.exceptions import ClientError
except Exception:  # noqa: BLE001

    class ClientError(Exception):
        def __init__(self, error_response, operation_name):
            super().__init__(f"{operation_name}: {error_response}")
            self.response = error_response
            self.operation_name = operation_name


ENV = {
    "BUCKET_PROC": "bucket-proc",
    "TABLE_NAME": "tabela",
    "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:topico",
    "REKOGNITION_ROLE_ARN": "arn:aws:iam::123456789012:role/rek",
}


# ---------------------------------------------------------------- MP4 mínimo
def _box(btype: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), btype) + payload


def build_mp4(duration_ms: int = 5000, codec: bytes = b"avc1") -> bytes:
    ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 0) + b"isom")
    mvhd = _box(
        b"mvhd",
        struct.pack(">I", 0) + struct.pack(">II", 0, 0) + struct.pack(">II", 1000, duration_ms) + b"\x00" * 80,
    )
    hdlr = _box(b"hdlr", struct.pack(">I", 0) + struct.pack(">I", 0) + b"vide" + b"\x00" * 13)
    entry = struct.pack(">I4s", 16, codec) + b"\x00" * 8
    stsd = _box(b"stsd", struct.pack(">II", 0, 1) + entry)
    stbl = _box(b"stbl", stsd)
    minf = _box(b"minf", stbl)
    mdia = _box(b"mdia", hdlr + minf)
    trak = _box(b"trak", mdia)
    moov = _box(b"moov", mvhd + trak)
    return ftyp + moov


MP4_BYTES = build_mp4()


# ------------------------------------------------------------------- stubs
class _Body:
    def __init__(self, data: bytes):
        self._data = data

    def read(self):
        return self._data


class FakeS3:
    def __init__(self, objects):
        self.objects = dict(objects)
        self.deleted = []

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {"ContentLength": len(self.objects[Key]), "Metadata": {}}

    def get_object(self, Bucket, Key, Range):
        start, end = Range.replace("bytes=", "").split("-")
        return {"Body": _Body(self.objects[Key][int(start) : int(end) + 1])}

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        self.objects.pop(Key, None)


class FakeTable:
    """Tabela em memória com put_item/update_item condicionais."""

    def __init__(self):
        self.items = {}

    @staticmethod
    def _conditional_failure(op):
        return ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "The conditional request failed"}},
            op,
        )

    def get_item(self, Key, ConsistentRead=False):
        item = self.items.get(Key["videoId"])
        return {"Item": dict(item)} if item is not None else {}

    def put_item(self, Item, ConditionExpression=None):
        if ConditionExpression == "attribute_not_exists(videoId)" and Item["videoId"] in self.items:
            raise self._conditional_failure("PutItem")
        self.items[Item["videoId"]] = dict(Item)

    def update_item(self, Key, UpdateExpression, ConditionExpression,
                    ExpressionAttributeNames=None, ExpressionAttributeValues=None):
        item = self.items.get(Key["videoId"])
        values = ExpressionAttributeValues or {}
        if ConditionExpression == "attribute_exists(videoId)":
            ok = item is not None
        elif ConditionExpression == "#s = :e":
            ok = item is not None and item.get("status") == values[":e"]
        else:  # pragma: no cover
            raise AssertionError(f"condição não suportada: {ConditionExpression}")
        if not ok:
            raise self._conditional_failure("UpdateItem")
        mapping = {":s": "status", ":c": "celebJobId", ":f": "faceJobId", ":u": "updatedAt", ":r": "reason"}
        for placeholder, attr in mapping.items():
            if placeholder in values:
                item[attr] = values[placeholder]


class FakeRekognition:
    def __init__(self, fail_for=()):
        self.fail_for = set(fail_for)  # nomes de objeto (key) cuja chamada falha
        self.calls = []  # (operação, key)

    def _start(self, op, Video, ClientRequestToken, NotificationChannel, JobTag):
        key = Video["S3Object"]["Name"]
        self.calls.append((op, key))
        if key in self.fail_for:
            raise RuntimeError("falha simulada do Rekognition")
        return {"JobId": f"{op}-{ClientRequestToken}"}

    def start_celebrity_recognition(self, **kwargs):
        return self._start("celebrity", **kwargs)

    def start_face_detection(self, **kwargs):
        return self._start("face", **kwargs)


# ------------------------------------------------------------- estratégias
video_ids = st.lists(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=8, max_size=36),
    min_size=1,
    max_size=3,
    unique=True,
)


def _event(keys):
    return {"Records": [{"s3": {"bucket": {"name": "bucket-proc"}, "object": {"key": k}}} for k in keys]}


@settings(max_examples=100, deadline=None)
@given(
    ids=video_ids,
    data=st.data(),
)
def test_eventos_repetidos_nao_duplicam_analises(ids, data):
    """**Validates: Requirements 3.2**"""
    keys = {vid: f"uploads/{vid}.mp4" for vid in ids}
    failing = {vid for vid in ids if data.draw(st.booleans(), label=f"falha_{vid}")}

    # Sequência de eventos: cada vídeo aparece ao menos uma vez, com repetições.
    sequence = list(ids) + data.draw(st.lists(st.sampled_from(ids), max_size=8), label="repeticoes")
    sequence = data.draw(st.permutations(sequence), label="ordem")
    batch = data.draw(st.integers(min_value=1, max_value=4), label="tamanho_lote")

    s3 = FakeS3({keys[v]: MP4_BYTES for v in ids})
    table = FakeTable()
    rek = FakeRekognition(fail_for={keys[v] for v in failing})

    results = {v: [] for v in ids}
    handler.set_clients(s3=s3, rekognition=rek, table=table)
    try:
        with mock.patch.dict(os.environ, ENV):
            for i in range(0, len(sequence), batch):
                chunk = sequence[i : i + batch]
                out = handler.lambda_handler(_event([keys[v] for v in chunk]))
                for v, r in zip(chunk, out["results"]):
                    results[v].append(r)
    finally:
        handler.reset_clients()

    for v in ids:
        key = keys[v]
        celeb = [c for c in rek.calls if c == ("celebrity", key)]
        face = [c for c in rek.calls if c == ("face", key)]
        # No máximo uma análise de cada tipo por vídeo (sem chamadas duplicadas).
        assert len(celeb) == 1
        assert len(face) == (0 if v in failing else 1)

        # Exatamente um evento processa o vídeo; os demais são ignorados.
        first = "failed" if v in failing else "analyzing"
        assert results[v].count(first) == 1
        assert results[v].count("duplicate") == len(results[v]) - 1

        item = table.items[v]
        assert item["status"] == ("FAILED" if v in failing else "ANALYZING")
        if v not in failing:
            assert item["celebJobId"] and item["faceJobId"]

    assert len(table.items) == len(ids)
    assert len(rek.calls) == sum(1 if v in failing else 2 for v in ids)


def test_mesmo_evento_duas_vezes_chama_rekognition_uma_vez():
    key = "uploads/abc12345-video.mp4"
    s3, table, rek = FakeS3({key: MP4_BYTES}), FakeTable(), FakeRekognition()
    handler.set_clients(s3=s3, rekognition=rek, table=table)
    try:
        with mock.patch.dict(os.environ, ENV):
            r1 = handler.lambda_handler(_event([key]))
            r2 = handler.lambda_handler(_event([key]))
    finally:
        handler.reset_clients()
    assert r1 == {"results": ["analyzing"]}
    assert r2 == {"results": ["duplicate"]}
    assert [op for op, _ in rek.calls] == ["celebrity", "face"]
    assert table.items["abc12345-video"]["status"] == "ANALYZING"
