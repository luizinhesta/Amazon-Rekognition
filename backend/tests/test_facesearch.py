"""Testes (com stubs) da pesquisa facial opcional: rota da API e coleta no handler de resultados."""
import json
import re

import pytest

from api import handler as api
from common.tokens import token_for
from results import collect
from results import handler as results

VIDEO_ID = "a" * 32
OTHER_JOB = "job-outro"


class ConditionalFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    """Tabela em memória com `get_item`/`update_item` suficientes para estes testes."""

    def __init__(self, items=None):
        self.items = {i["videoId"]: dict(i) for i in (items or [])}
        self.updates = 0

    def get_item(self, Key, ConsistentRead=False):
        item = self.items.get(Key["videoId"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, Key, UpdateExpression, ConditionExpression,
                    ExpressionAttributeNames=None, ExpressionAttributeValues=None):
        item = self.items.get(Key["videoId"])
        if item is None:
            raise ConditionalFailed()
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        assert ConditionExpression == "attribute_exists(videoId)"
        for part in re.split(r",\s*(?=\w+ = )", UpdateExpression[len("SET "):]):
            attr, expr = [s.strip() for s in part.split(" = ", 1)]
            attr = names.get(attr, attr)
            m = re.fullmatch(r"if_not_exists\((\w+), (:\w+)\)", expr)
            if m:
                item.setdefault(attr, values[m.group(2)])
            else:
                item[attr] = values[expr]
        self.updates += 1


class FakeRekognition:
    def __init__(self, pages=None):
        self.start_calls = []
        self.pages = pages or []
        self.get_calls = []

    def start_face_search(self, **kw):
        self.start_calls.append(kw)
        return {"JobId": "job-fs-1"}

    def get_face_search(self, **kw):
        self.get_calls.append(kw)
        index = int(kw["NextToken"]) if kw.get("NextToken") else 0
        out = {"JobStatus": "SUCCEEDED", "Persons": self.pages[index]}
        if index + 1 < len(self.pages):
            out["NextToken"] = str(index + 1)
        return out


class FakeS3:
    def __init__(self):
        self.puts = []

    def put_object(self, **kw):
        self.puts.append(kw)


def person(t, idx, matches):
    return {
        "Timestamp": t,
        "Person": {"Index": idx, "Face": {
            "BoundingBox": {"Left": 0.1, "Top": 0.2, "Width": 0.3, "Height": 0.4},
            "Confidence": 99.0}},
        "FaceMatches": [
            {"Similarity": s, "Face": {"FaceId": f"f-{cid}", "ExternalImageId": cid}}
            for cid, s in matches
        ],
    }


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("BUCKET_PROC", "bucket-proc")
    monkeypatch.setenv("TABLE_NAME", "tabela")
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:111111111111:topico")
    monkeypatch.setenv("REKOGNITION_ROLE_ARN", "arn:aws:iam::111111111111:role/rek")
    monkeypatch.setenv("COLLECTION_ID", "minha-colecao")
    monkeypatch.setenv("FACE_SEARCH_ENABLED", "true")
    saved = dict(api._clients)
    api._clients.clear()
    yield
    api._clients.clear()
    api._clients.update(saved)


def post_event(video_id=VIDEO_ID):
    return {"requestContext": {"http": {"method": "POST", "path": f"/videos/{video_id}/facesearch"}}}


def install(table, rek):
    api._clients["table"] = table
    api._clients["rekognition"] = rek


# ------------------------------------------------------------------ API
def test_config_exposes_face_search_flag(env, monkeypatch):
    install(FakeTable(), FakeRekognition())
    body = json.loads(api.lambda_handler({"requestContext": {"http": {"method": "GET", "path": "/config"}}})["body"])
    assert body["faceSearchEnabled"] is True
    monkeypatch.setenv("FACE_SEARCH_ENABLED", "false")
    body = json.loads(api.lambda_handler({"requestContext": {"http": {"method": "GET", "path": "/config"}}})["body"])
    assert body["faceSearchEnabled"] is False


def test_start_face_search_ok_and_idempotent(env):
    table = FakeTable([{"videoId": VIDEO_ID, "status": "COMPLETED"}])
    rek = FakeRekognition()
    install(table, rek)

    resp = api.lambda_handler(post_event())

    assert resp["statusCode"] == 202
    assert len(rek.start_calls) == 1
    call = rek.start_calls[0]
    assert call["ClientRequestToken"] == token_for(VIDEO_ID, "facesearch")
    assert call["JobTag"] == "facesearch"
    assert call["CollectionId"] == "minha-colecao"
    assert call["Video"] == {"S3Object": {"Bucket": "bucket-proc", "Name": f"uploads/{VIDEO_ID}.mp4"}}
    assert call["NotificationChannel"] == {
        "SNSTopicArn": "arn:aws:sns:us-east-1:111111111111:topico",
        "RoleArn": "arn:aws:iam::111111111111:role/rek",
    }
    item = table.items[VIDEO_ID]
    assert item["status"] == "COMPLETED"  # status do fluxo principal intacto
    assert item["faceSearchJobId"] == "job-fs-1"
    assert item["faceSearchStatus"] == "IN_PROGRESS"

    again = api.lambda_handler(post_event())
    assert again["statusCode"] == 200
    assert len(rek.start_calls) == 1  # não chama o Rekognition de novo


def test_start_face_search_rejections(env, monkeypatch):
    rek = FakeRekognition()
    install(FakeTable([
        {"videoId": VIDEO_ID, "status": "ANALYZING"},
        {"videoId": "b" * 32, "status": "COMPLETED"},
    ]), rek)

    assert api.lambda_handler(post_event())["statusCode"] == 409
    assert api.lambda_handler(post_event("c" * 32))["statusCode"] == 404
    assert api.lambda_handler(post_event("invalido"))["statusCode"] == 404
    monkeypatch.setenv("FACE_SEARCH_ENABLED", "")
    assert api.lambda_handler(post_event("b" * 32))["statusCode"] == 403
    assert rek.start_calls == []


class FakeS3Get:
    """S3 mínimo para GET /videos/{id}: results vazio e URLs previsíveis."""

    def __init__(self):
        self.presigned = []

    def get_object(self, Bucket, Key):
        class Body:
            def read(self):
                return b'{"detections": [], "actors": []}'
        return {"Body": Body()}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        self.presigned.append((Params["Key"], ExpiresIn))
        return f"https://exemplo/{Params['Key']}?ttl={ExpiresIn}"


def get_video_event(video_id=VIDEO_ID):
    return {"requestContext": {"http": {"method": "GET", "path": f"/videos/{video_id}"}}}


def test_get_video_exposes_face_search_url_only_when_completed(env):
    s3 = FakeS3Get()
    api._clients["s3"] = s3
    table = FakeTable([
        {"videoId": VIDEO_ID, "status": "COMPLETED", "faceSearchStatus": "COMPLETED"},
        {"videoId": "b" * 32, "status": "COMPLETED", "faceSearchStatus": "IN_PROGRESS"},
        {"videoId": "c" * 32, "status": "COMPLETED"},
    ])
    install(table, FakeRekognition())

    body = json.loads(api.lambda_handler(get_video_event())["body"])
    assert body["faceSearchStatus"] == "COMPLETED"
    assert f"results/{VIDEO_ID}.facesearch.json" in body["faceSearchUrl"]
    assert body["resultsUrl"] and body["videoUrl"]
    assert all(1 <= ttl <= 3600 for _, ttl in s3.presigned)

    body = json.loads(api.lambda_handler(get_video_event("b" * 32))["body"])
    assert body["faceSearchStatus"] == "IN_PROGRESS"
    assert "faceSearchUrl" not in body

    body = json.loads(api.lambda_handler(get_video_event("c" * 32))["body"])
    assert "faceSearchStatus" not in body and "faceSearchUrl" not in body


# ------------------------------------------------------------ resultados
def sns_msg(status="SUCCEEDED", job_id="job-fs-1"):
    return {
        "JobId": job_id, "Status": status, "API": "StartFaceSearch", "JobTag": "facesearch",
        "Video": {"S3ObjectName": f"uploads/{VIDEO_ID}.mp4", "S3Bucket": "bucket-proc"},
    }


def make_cfg(monkeypatch):
    monkeypatch.setenv("BUCKET_PROC", "bucket-proc")
    monkeypatch.setenv("COLLECTION_ID", "minha-colecao")
    from common import config
    return config.load()


def test_get_face_search_paginates():
    rek = FakeRekognition(pages=[[person(0, 0, [])], [person(100, 1, [])], [person(200, 2, [])]])
    persons = collect.get_face_search(rek, "job-fs-1")
    assert [p["Timestamp"] for p in persons] == [0, 100, 200]
    assert all(c["JobId"] == "job-fs-1" and c["MaxResults"] == 1000 for c in rek.get_calls)


def test_results_writes_facesearch_json_without_touching_main_flow(monkeypatch):
    cfg = make_cfg(monkeypatch)
    original = {"videoId": VIDEO_ID, "status": "COMPLETED", "celebDone": True, "faceDone": True,
                "durationMs": 1000, "faceSearchJobId": "job-fs-1", "faceSearchStatus": "IN_PROGRESS"}
    table = FakeTable([original])
    rek = FakeRekognition(pages=[
        [person(0, 0, [("c1", 80.0), ("c2", 95.5)])],
        [person(500, 1, [])],
    ])
    s3 = FakeS3()

    action = results.handle_message(table, rek, s3, cfg, sns_msg())

    assert action == "FACESEARCH_COMPLETED"
    assert len(s3.puts) == 1
    put = s3.puts[0]
    assert put["Key"] == f"results/{VIDEO_ID}.facesearch.json"
    body = json.loads(put["Body"].decode("utf-8"))
    assert body["collectionId"] == "minha-colecao"
    assert [d["t"] for d in body["detections"]] == [0, 500]
    assert [m["celebrityId"] for m in body["detections"][0]["matches"]] == ["c2", "c1"]
    assert body["detections"][1]["matches"] == []
    item = table.items[VIDEO_ID]
    assert item["faceSearchStatus"] == "COMPLETED"
    assert item["faceSearchKey"] == put["Key"]
    for key in ("status", "celebDone", "faceDone", "durationMs"):
        assert item[key] == original[key]


def test_results_facesearch_failed_and_foreign_job(monkeypatch):
    cfg = make_cfg(monkeypatch)
    table = FakeTable([{"videoId": VIDEO_ID, "status": "COMPLETED", "faceSearchJobId": "job-fs-1"}])
    rek, s3 = FakeRekognition(), FakeS3()

    assert results.handle_message(table, rek, s3, cfg, sns_msg(job_id=OTHER_JOB)) == "IGNORE"
    assert table.items[VIDEO_ID].get("faceSearchStatus") is None

    assert results.handle_message(table, rek, s3, cfg, sns_msg("FAILED")) == "FACESEARCH_FAILED"
    assert table.items[VIDEO_ID]["faceSearchStatus"] == "FAILED"
    assert table.items[VIDEO_ID]["status"] == "COMPLETED"
    assert s3.puts == [] and rek.get_calls == []
