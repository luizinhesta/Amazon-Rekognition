"""Teste de propriedade da coleta paginada (`results.collect.get_all`).

Feature: amazon-rekognition-video, Property 7: Paginação completa
"""
from hypothesis import given, settings, strategies as st

from results.collect import get_all


class FakeRekognition:
    """Simula uma chamada `Get*` paginada por `NextToken`, sem boto3."""

    def __init__(self, pages, items_key, empty_token=None):
        self.pages = pages
        self.items_key = items_key
        self.empty_token = empty_token  # valor usado na última página
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(dict(kwargs))
        token = kwargs.get("NextToken")
        index = 0 if token is None else int(token.split("-")[1])
        response = {"JobStatus": "SUCCEEDED", self.items_key: self.pages[index]}
        if index + 1 < len(self.pages):
            response["NextToken"] = f"tok-{index + 1}"
        elif self.empty_token is not ...:
            response["NextToken"] = self.empty_token
        return response


# Lista de páginas; páginas intermediárias podem ser vazias.
pages_strategy = st.lists(
    st.lists(
        st.fixed_dictionaries(
            {"Timestamp": st.integers(min_value=0, max_value=10**7),
             "Id": st.integers()}
        ),
        max_size=8,
    ),
    min_size=1,
    max_size=10,
)


@settings(max_examples=100)
@given(
    pages=pages_strategy,
    items_key=st.sampled_from(["Faces", "Celebrities"]),
    last_token=st.sampled_from([..., None, ""]),
)
def test_get_all_returns_every_item_in_order_and_consumes_all_pages(
    pages, items_key, last_token
):
    """**Validates: Requirements 4.5**"""
    fn = FakeRekognition(pages, items_key, empty_token=last_token)

    result = get_all(fn, items_key, JobId="job-1", MaxResults=1000)

    expected = [item for page in pages for item in page]
    assert result == expected
    # Todas as páginas foram consumidas, cada uma exatamente uma vez.
    assert len(fn.calls) == len(pages)
    # A primeira chamada não traz token; as seguintes seguem a cadeia de tokens.
    assert "NextToken" not in fn.calls[0]
    for i, call in enumerate(fn.calls[1:], start=1):
        assert call["NextToken"] == f"tok-{i}"
    # Os demais argumentos são repassados em todas as chamadas.
    for call in fn.calls:
        assert call["JobId"] == "job-1"
        assert call["MaxResults"] == 1000


def test_get_all_ignores_caller_next_token_and_missing_items_key():
    """Exemplo: NextToken do chamador é descartado; página sem a chave vira vazia."""
    calls = []

    def fn(**kw):
        calls.append(dict(kw))
        if "NextToken" not in kw:
            return {"NextToken": "tok-1"}  # sem a chave de itens
        return {"Faces": [{"Timestamp": 1}]}

    result = get_all(fn, "Faces", JobId="j", NextToken="velho")

    assert result == [{"Timestamp": 1}]
    assert "NextToken" not in calls[0]
    assert calls[1]["NextToken"] == "tok-1"
