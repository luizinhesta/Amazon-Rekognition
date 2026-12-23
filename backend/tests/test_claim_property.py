"""Propriedade 6: claim único do processamento de resultados.

Para qualquer ordem e duplicação de notificações SNS, exatamente uma invocação
recebe `PROCESS` (quando os dois jobs concluem antes de qualquer falha) e os
estados terminais ignoram toda notificação.

**Validates: Requirements 4.2, 4.4, 4.8**

A tabela é um modelo em memória que respeita `ConditionExpression`: só aceita as
formas de expressão que `results/claim.py` realmente envia (conjunção de
`attr = :v` e `attr IN (:a, :b)`, com `#nomes`) e levanta erro para qualquer
outra, evitando que o teste passe com uma simulação mais permissiva que o
DynamoDB.
"""
import re
from copy import deepcopy

from hypothesis import given, settings, strategies as st

from results import claim
from results.claim import Action

VIDEO_ID = "video-1"
TERMINAL_STATES = ["PROCESSING_RESULTS", "COMPLETED", "FAILED", "REJECTED"]


class FakeConditionalCheckFailed(Exception):
    """Imita botocore.exceptions.ClientError o suficiente para ddb.is_conditional_failure."""

    def __init__(self):
        super().__init__("ConditionalCheckFailedException")
        self.response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class InMemoryTable:
    """Tabela com `get_item` e `update_item` condicional, uma chave `videoId`."""

    def __init__(self, item=None):
        self.items = {}
        if item is not None:
            self.items[item["videoId"]] = deepcopy(item)
        self.update_calls = 0

    # -- API usada por common.ddb.get_item --
    def get_item(self, Key, ConsistentRead=False):
        item = self.items.get(Key["videoId"])
        return {"Item": deepcopy(item)} if item is not None else {}

    # -- API usada por common.ddb.update_conditional --
    def update_item(
        self,
        Key,
        UpdateExpression,
        ConditionExpression,
        ExpressionAttributeNames=None,
        ExpressionAttributeValues=None,
    ):
        self.update_calls += 1
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        item = self.items.get(Key["videoId"])
        current = item if item is not None else {}

        if not self._condition_holds(ConditionExpression, current, names, values):
            raise FakeConditionalCheckFailed()

        target = self.items.setdefault(Key["videoId"], {"videoId": Key["videoId"]})
        for attr, value in self._parse_set(UpdateExpression, names, values):
            target[attr] = deepcopy(value)

    @staticmethod
    def _attr(token, names):
        return names[token] if token.startswith("#") else token

    def _condition_holds(self, expression, item, names, values):
        for clause in expression.split(" AND "):
            clause = clause.strip()
            m_in = re.fullmatch(r"(\S+) IN \(([^)]*)\)", clause)
            m_eq = re.fullmatch(r"(\S+) = (:\w+)", clause)
            if m_in:
                attr = self._attr(m_in.group(1), names)
                options = [values[p.strip()] for p in m_in.group(2).split(",")]
                if attr not in item or item[attr] not in options:
                    return False
            elif m_eq:
                attr = self._attr(m_eq.group(1), names)
                if attr not in item or item[attr] != values[m_eq.group(2)]:
                    return False
            else:
                raise NotImplementedError(f"ConditionExpression não suportada: {clause!r}")
        return True

    def _parse_set(self, expression, names, values):
        assert expression.startswith("SET "), expression
        pairs = []
        for part in expression[len("SET "):].split(","):
            m = re.fullmatch(r"\s*(\S+) = (:\w+)\s*", part)
            if not m:
                raise NotImplementedError(f"UpdateExpression não suportada: {part!r}")
            pairs.append((self._attr(m.group(1), names), values[m.group(2)]))
        return pairs


def _record(status="ANALYZING", **extra):
    item = {"videoId": VIDEO_ID, "status": status}
    item.update(extra)
    return item


notifications = st.lists(
    st.tuples(
        st.sampled_from(["celebrity", "face", "other"]),
        st.sampled_from(["SUCCEEDED", "FAILED", "OTHER"]),
    ),
    min_size=0,
    max_size=25,
)


def _first_index(events, predicate):
    for i, ev in enumerate(events):
        if predicate(ev):
            return i
    return None


@settings(max_examples=200, deadline=None)
@given(events=notifications)
def test_claim_unico_para_qualquer_ordem_e_duplicacao(events):
    table = InMemoryTable(_record("ANALYZING"))

    actions = [claim.apply_notification(table, VIDEO_ID, tag, status) for tag, status in events]

    # Modelo de referência independente da implementação.
    inf = float("inf")
    celeb = _first_index(events, lambda e: e == ("celebrity", "SUCCEEDED"))
    face = _first_index(events, lambda e: e == ("face", "SUCCEEDED"))
    failed = _first_index(events, lambda e: e[1] == "FAILED")
    done_at = max(celeb, face) if celeb is not None and face is not None else inf
    failed_at = failed if failed is not None else inf

    process_indexes = [i for i, a in enumerate(actions) if a == Action.PROCESS]
    final = table.items[VIDEO_ID]

    if done_at < failed_at:
        # Os dois jobs concluíram antes de qualquer falha: exatamente um PROCESS.
        assert process_indexes == [done_at]
        assert final["status"] == "PROCESSING_RESULTS"
        # Estado terminal: tudo que vem depois é ignorado.
        assert all(a == Action.IGNORE for a in actions[done_at + 1:])
    else:
        assert process_indexes == []
        assert final["status"] == ("FAILED" if failed_at != inf else "ANALYZING")
        if failed_at != inf:
            assert all(a == Action.IGNORE for a in actions[failed_at + 1:])
            assert actions[failed_at] == Action.FAIL


@settings(max_examples=100, deadline=None)
@given(
    status=st.sampled_from(TERMINAL_STATES),
    events=notifications,
    celeb_done=st.booleans(),
    face_done=st.booleans(),
)
def test_estados_terminais_ignoram_toda_notificacao(status, events, celeb_done, face_done):
    original = _record(status, celebDone=celeb_done, faceDone=face_done, reason="x")
    table = InMemoryTable(original)

    actions = [claim.apply_notification(table, VIDEO_ID, tag, st_) for tag, st_ in events]

    assert all(a == Action.IGNORE for a in actions)
    assert table.items[VIDEO_ID] == original
    assert table.update_calls == 0


@settings(max_examples=50, deadline=None)
@given(events=notifications)
def test_registro_inexistente_e_ignorado(events):
    table = InMemoryTable()

    actions = [claim.apply_notification(table, VIDEO_ID, tag, status) for tag, status in events]

    assert all(a == Action.IGNORE for a in actions)
    assert table.items == {}


@settings(max_examples=100, deadline=None)
@given(duplicates=st.integers(min_value=1, max_value=15), tag=st.sampled_from(["celebrity", "face"]))
def test_claim_unico_com_ambos_jobs_ja_concluidos(duplicates, tag):
    """Notificação reentregue com os dois flags já verdadeiros: só um vence o claim."""
    table = InMemoryTable(_record("ANALYZING", celebDone=True, faceDone=True))

    actions = [claim.apply_notification(table, VIDEO_ID, tag, "SUCCEEDED") for _ in range(duplicates)]

    assert actions.count(Action.PROCESS) == 1
    assert actions[0] == Action.PROCESS
    assert table.items[VIDEO_ID]["status"] == "PROCESSING_RESULTS"


@settings(max_examples=100, deadline=None)
@given(events=notifications)
def test_em_validating_nunca_ha_process(events):
    """Enquanto o vídeo está em VALIDATING, nenhuma invocação deve receber PROCESS."""
    table = InMemoryTable(_record("VALIDATING"))

    actions = [claim.apply_notification(table, VIDEO_ID, tag, status) for tag, status in events]

    assert Action.PROCESS not in actions
    assert table.items[VIDEO_ID]["status"] in ("VALIDATING", "FAILED")
