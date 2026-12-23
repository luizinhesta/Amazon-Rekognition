"""Testes das rotas de coleção personalizada (tarefa 12.1) com stubs manuais.

**Validates: Requirements 14.1, 14.2**
"""
import json

import pytest

from api import handler as h


class ClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class StubRekognition:
    def __init__(self, exists=False, existing_faces=(), no_face=(), fail=None):
        self.exists = exists
        self.faces = [{"ExternalImageId": e} for e in existing_faces]
        self.no_face = set(no_face)
        self.fail = fail or {}
        self.create_calls = []
        self.index_calls = []

    def create_collection(self, CollectionId):
        self.create_calls.append(CollectionId)
        if self.exists:
            raise ClientError("ResourceAlreadyExistsException")
        return {"StatusCode": 200}

    def list_faces(self, CollectionId, NextToken=None):
        if NextToken is None and len(self.faces) > 1:
            return {"Faces": self.faces[:1], "NextToken": "p2"}
        return {"Faces": self.faces[1:] if NextToken else self.faces}

    def index_faces(self, **kw):
        self.index_calls.append(kw)
        cid = kw["ExternalImageId"]
        if cid in self.fail:
            raise ClientError(self.fail[cid])
        return {"FaceRecords": [] if cid in self.no_face else [{"Face": {}}]}


class StubS3:
    def __init__(self, keys):
        self.keys = keys

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        assert Prefix == "portraits/"
        if ContinuationToken is None and len(self.keys) > 1:
            return {"Contents": [{"Key": k} for k in self.keys[:1]], "IsTruncated": True, "NextContinuationToken": "n"}
        rest = self.keys[1:] if ContinuationToken else self.keys
        return {"Contents": [{"Key": k} for k in rest], "IsTruncated": False}

    def head_object(self, Bucket, Key):
        if Key not in self.keys:
            raise ClientError("404")
        return {}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("FACE_SEARCH_ENABLED", "true")
    monkeypatch.setenv("BUCKET_PROC", "bucket")
    monkeypatch.delenv("COLLECTION_ID", raising=False)
    monkeypatch.setattr(h, "_clients", {})


def _event(path, body=None):
    ev = {"requestContext": {"http": {"method": "POST", "path": path}}}
    if body is not None:
        ev["body"] = json.dumps(body)
    return ev


def test_create_collection_cria_e_e_idempotente():
    rek = StubRekognition()
    assert h.create_collection(rek, "c") is True
    assert h.create_collection(StubRekognition(exists=True), "c") is False


def test_create_collection_propaga_outros_erros():
    class Rek:
        def create_collection(self, CollectionId):
            raise ClientError("AccessDeniedException")

    with pytest.raises(ClientError):
        h.create_collection(Rek(), "c")


def test_rota_collection_via_handler(env):
    h._clients["rekognition"] = StubRekognition(exists=True)
    resp = h.lambda_handler(_event("/collection"))
    assert resp["statusCode"] == 200
    assert json.loads(resp["body"]) == {"collectionId": h.DEFAULT_COLLECTION_ID, "created": False}


def test_rotas_desabilitadas_retornam_403(env, monkeypatch):
    monkeypatch.setenv("FACE_SEARCH_ENABLED", "false")
    assert h.lambda_handler(_event("/collection"))["statusCode"] == 403
    assert h.lambda_handler(_event("/collection/index"))["statusCode"] == 403


def test_metodo_get_nao_permitido(env):
    ev = _event("/collection")
    ev["requestContext"]["http"]["method"] = "GET"
    assert h.lambda_handler(ev)["statusCode"] == 405


def test_index_usa_celebrity_id_como_external_image_id(env):
    rek = StubRekognition(existing_faces=["b"], no_face=["d"], fail={"e": "InvalidImageFormatException"})
    h._clients["rekognition"] = rek
    h._clients["s3"] = StubS3(
        ["portraits/a.jpg", "portraits/b.jpg", "portraits/c.png", "portraits/d.jpg", "portraits/e.jpg",
         "portraits/leia.txt", "portraits/sub/x.jpg", "uploads/z.mp4"]
    )
    resp = h.lambda_handler(_event("/collection/index"))
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["indexed"] == ["a", "c"]
    assert body["skipped"] == ["b"]
    assert {f["celebrityId"]: f["reason"] for f in body["failed"]} == {
        "d": "NO_FACE_INDEXED",
        "e": "InvalidImageFormatException",
    }
    by_id = {c["ExternalImageId"]: c for c in rek.index_calls}
    assert by_id["a"]["Image"] == {"S3Object": {"Bucket": "bucket", "Name": "portraits/a.jpg"}}
    assert by_id["c"]["Image"]["S3Object"]["Name"] == "portraits/c.png"
    assert all(c["CollectionId"] == h.DEFAULT_COLLECTION_ID and c["MaxFaces"] == 1 for c in rek.index_calls)


def test_index_com_lista_explicita_e_retrato_ausente(env):
    rek = StubRekognition()
    h._clients["rekognition"] = rek
    h._clients["s3"] = StubS3(["portraits/a.jpg"])
    resp = h.lambda_handler(_event("/collection/index", {"celebrityIds": ["a", "zz", "a"]}))
    body = json.loads(resp["body"])
    assert body["indexed"] == ["a"]
    assert body["failed"] == [{"celebrityId": "zz", "reason": "PORTRAIT_NOT_FOUND"}]
    assert len(rek.index_calls) == 1


def test_index_rejeita_ids_invalidos(env):
    h._clients["rekognition"] = StubRekognition()
    h._clients["s3"] = StubS3([])
    for bad in ({"celebrityIds": "a"}, {"celebrityIds": ["../x"]}, {"celebrityIds": [1]}):
        assert h.lambda_handler(_event("/collection/index", bad))["statusCode"] == 400
