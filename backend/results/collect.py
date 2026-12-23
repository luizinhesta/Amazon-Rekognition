"""Coleta paginada dos resultados do Rekognition Video."""

MAX_RESULTS = 1000  # máximo aceito por página pelo Rekognition


def get_all(fn, items_key, **kw):
    """Percorre todas as páginas de uma chamada `Get*` do Rekognition.

    `fn` é o método do cliente (ex.: `client.get_face_detection`), `items_key`
    é a chave da lista na resposta (ex.: `"Faces"`) e `kw` são os argumentos
    da chamada. Enquanto a resposta trouxer `NextToken`, solicita a página
    seguinte. Retorna todos os itens na ordem original.
    """
    items = []
    params = dict(kw)
    params.pop("NextToken", None)
    token = None
    while True:
        if token:
            params["NextToken"] = token
        response = fn(**params)
        items.extend(response.get(items_key) or [])
        token = response.get("NextToken")
        if not token:
            return items


def get_celebrities(client, job_id):
    """Retorna todos os registros de `GetCelebrityRecognition` do job."""
    return get_all(
        client.get_celebrity_recognition,
        "Celebrities",
        JobId=job_id,
        MaxResults=MAX_RESULTS,
    )


def get_face_search(client, job_id):
    """Retorna todos os registros (`Persons`) de `GetFaceSearch` do job."""
    return get_all(
        client.get_face_search,
        "Persons",
        JobId=job_id,
        MaxResults=MAX_RESULTS,
        SortBy="TIMESTAMP",
    )


def get_faces(client, job_id):
    """Retorna todos os registros de `GetFaceDetection` do job."""
    return get_all(
        client.get_face_detection,
        "Faces",
        JobId=job_id,
        MaxResults=MAX_RESULTS,
    )
