"""As 14 regras da Camada A de IBS/CBS (spec 05 §6).

Contrato de qualidade: **duas fixtures por regra**. Uma que a regra reprova e
uma que ela aprova. Sem as duas, a regra não entra — regra que só tem fixture de
reprovação pode estar acusando o mundo inteiro, e regra que só tem fixture de
aprovação pode estar morta.

A fixture de aprovação é sempre a mesma: `exemplos/nfe-ibs-cbs.xml`, uma nota
correta e completa. Cada teste de reprovação estraga um pedaço dela. Isso torna
o teste de ausência de falso positivo (`test_nota_correta_passa_sem_nenhum_erro`)
o mais importante do repositório: ele é o que garante que nenhuma das outras
regras acusa quem não fez nada de errado.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fiscal_mcp import schema  # noqa: E402
from fiscal_mcp.regras import carrega  # noqa: E402
from fiscal_mcp.validador import valida_nfe  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
CORRETA = (RAIZ / "exemplos" / "nfe-ibs-cbs.xml").read_text(encoding="utf-8")


def achados(xml: str, severidade: str | None = None) -> list[dict]:
    r = valida_nfe(xml)
    return [a for a in r["achados"] if severidade is None or a["severidade"] == severidade]


def ids(xml: str, severidade: str | None = None) -> set[str]:
    return {a["id"] for a in achados(xml, severidade)}


def quebra(*trocas: tuple[str, str]) -> str:
    """A nota correta com um pedaço estragado. Falha alto se o alvo não existe."""
    xml = CORRETA
    for de, para in trocas:
        assert de in xml, f"a fixture mudou: '{de}' não está mais no XML"
        xml = xml.replace(de, para, 1)
    return xml


# ---- o teste que mais importa --------------------------------------------

def test_nota_correta_passa_sem_nenhum_erro():
    """Uma nota válida e completa com IBS/CBS não pode gerar UM erro sequer.

    É o teste que sustenta a promessa do projeto. Falso positivo em nota real
    destrói a confiança de forma irreversível: o validador é desinstalado no
    mesmo dia e não volta.
    """
    r = valida_nfe(CORRETA)
    assert r["erros"] == 0, [a["id"] for a in r["achados"] if a["severidade"] == "erro"]
    assert r["ok"]


def test_nota_correta_nao_gera_nem_aviso_de_ibs():
    """Aviso indevido também é ruído. A nota está certa: o laudo fica limpo."""
    assert not [a for a in achados(CORRETA) if a["id"].startswith("ibs-")]


# ---- L-01 · CST existe na tabela oficial ---------------------------------

def test_cst_inexistente_e_reprovado():
    xml = quebra(("<CST>000</CST>", "<CST>999</CST>"))
    assert "ibs-cst-existe" in ids(xml, "erro")


# ---- L-02 · cClassTrib começa pelo CST -----------------------------------

def test_cclasstrib_que_nao_casa_com_o_cst_e_reprovado():
    """O erro mais comum em produção: classificação genérica para todos os itens."""
    xml = quebra(("<cClassTrib>000001</cClassTrib>", "<cClassTrib>200001</cClassTrib>"))
    assert "ibs-cclasstrib-prefixo-cst" in ids(xml, "erro")


# ---- L-03 · cClassTrib existe --------------------------------------------

def test_cclasstrib_inexistente_e_reprovado():
    xml = quebra(
        ("<CST>000</CST>", "<CST>999</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>999999</cClassTrib>"),
    )
    assert "ibs-cclasstrib-existe" in ids(xml, "erro")


@pytest.mark.parametrize("modelo", ["55", "65"])
def test_cclasstrib_inexistente_gera_so_o_erro_de_existencia(modelo):
    """Código que não existe não pode ganhar também "existe, mas não para o modelo".

    CST correto e prefixo coerente, para isolar o cClassTrib: o único achado de
    tabela tem de ser `ibs-cclasstrib-existe`.
    """
    xml = quebra(
        ("<mod>55</mod>", f"<mod>{modelo}</mod>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>000999</cClassTrib>"),
    )
    de_tabela = {a["id"] for a in achados(xml) if a["id"].startswith("ibs-cclasstrib")}
    assert de_tabela == {"ibs-cclasstrib-existe"}, achados(xml)
    existe = [a for a in achados(xml, "erro") if a["id"] == "ibs-cclasstrib-existe"]
    assert "não existe na tabela" in existe[0]["detalhe"]
    assert not any("existe, mas não" in a.get("acao", "") for a in achados(xml, "erro"))


def test_regra_com_recorte_por_codigo_tem_filtro():
    """Recorte por código só existe em regra com filtro — que agora não julga existência."""
    from fiscal_mcp.regras import carrega

    transicao = [r for r in carrega() if r.somente]
    assert transicao, "esperava ao menos uma regra de transição"
    for r in transicao:
        assert r.filtro, f"{r.id}: o recorte por código só faz sentido com filtro"


def _sem_irma_de_existencia(regras) -> list[str]:
    """Regras em_tabela com filtro ou recorte que não têm irmã julgando existência.

    Regra com filtro (ou recorte por código/modelo) não diz nada sobre código
    inexistente. Quem diz é a irmã sem filtro e sem recorte, no mesmo campo,
    tabela e coluna. Sem ela, código inexistente passaria calado.
    """
    def restrita(r):
        return bool(r.filtro or r.somente or r.exceto or r.modelos or r.exceto_nos_modelos)

    tabela = [r for r in regras if r.tipo == "em_tabela"]
    plenas = {(r.campo, r.tabela, r.coluna) for r in tabela if not restrita(r)}
    return [r.id for r in tabela if restrita(r) and (r.campo, r.tabela, r.coluna) not in plenas]


def test_toda_regra_em_tabela_restrita_tem_irma_que_julga_existencia():
    from fiscal_mcp.regras import carrega

    assert _sem_irma_de_existencia(carrega()) == []


def test_o_guarda_acusa_regra_restrita_sem_irma():
    """Contraprova: sem a ibs-cclasstrib-existe, as duas de modelo ficam órfãs."""
    from fiscal_mcp.regras import carrega

    sem_existe = [r for r in carrega() if r.id != "ibs-cclasstrib-existe"]
    assert set(_sem_irma_de_existencia(sem_existe)) == {
        "ibs-cclasstrib-modelo", "ibs-cclasstrib-modelo-transicao",
    }


# ---- L-04 · cClassTrib permitido no modelo -------------------------------

def test_cclasstrib_nao_permitido_no_modelo_e_reprovado():
    """`200001` existe na tabela, mas os indicadores dizem que não vale em NF-e."""
    xml = quebra(
        ("<CST>000</CST>", "<CST>200</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>200001</cClassTrib>"),
    )
    achado = [a for a in achados(xml, "erro") if a["id"] == "ibs-cclasstrib-modelo"]
    assert achado, ids(xml, "erro")
    assert "modelo 55" in achado[0]["detalhe"]


# ---- tabela da SVRS publicada em 01/10/2026 e 30/10/2026 ------------------
#
# As regras L-01 a L-04 não mudaram: o que muda é o dado que elas consultam.
# Estes testes travam o comportamento que a tabela nova trouxe, para que uma
# troca de tabela futura que desfaça algo disso apareça como teste vermelho.

REGRAS_DE_TABELA = {
    "ibs-cst-existe", "ibs-cclasstrib-prefixo-cst",
    "ibs-cclasstrib-existe", "ibs-cclasstrib-modelo",
}


@pytest.mark.parametrize("cst,cclasstrib", [
    ("550", "550026"), ("550", "550027"), ("550", "550028"), ("550", "550029"),
])
def test_cclasstrib_novo_com_o_cst_correto_e_aceito_em_nfe(cst, cclasstrib):
    """Os quatro códigos novos de CST 550 valem em NF-e (IndNfe) desde 01/10/2026."""
    xml = quebra(
        ("<CST>000</CST>", f"<CST>{cst}</CST>"),
        ("<cClassTrib>000001</cClassTrib>", f"<cClassTrib>{cclasstrib}</cClassTrib>"),
    )
    assert not ids(xml, "erro") & REGRAS_DE_TABELA, ids(xml, "erro")


def test_cclasstrib_novo_com_o_cst_errado_continua_reprovado():
    xml = quebra(("<cClassTrib>000001</cClassTrib>", "<cClassTrib>550026</cClassTrib>"))
    assert "ibs-cclasstrib-prefixo-cst" in ids(xml, "erro")


def test_000006_existe_mas_so_vale_para_nfse():
    """`000006` (autônomo) é novo, mas a tabela marca IndNfe e IndNfce falsos.

    Em NF-e ele deixa de ser "código inexistente" e passa a ser "código fora do
    modelo" — o laudo precisa dizer a coisa certa.
    """
    xml = quebra(("<cClassTrib>000001</cClassTrib>", "<cClassTrib>000006</cClassTrib>"))
    erros = ids(xml, "erro")
    assert "ibs-cclasstrib-existe" not in erros
    assert "ibs-cclasstrib-prefixo-cst" not in erros
    assert "ibs-cclasstrib-modelo" in erros


@pytest.mark.parametrize("cclasstrib", ["410022", "410023", "410024", "410025"])
def test_cclasstrib_que_passou_a_valer_em_nfe_e_aceito(cclasstrib):
    """A publicação de 01/10/2026 ligou IndNfe nestes quatro códigos de CST 410."""
    xml = quebra(
        ("<CST>000</CST>", "<CST>410</CST>"),
        ("<cClassTrib>000001</cClassTrib>", f"<cClassTrib>{cclasstrib}</cClassTrib>"),
    )
    assert "ibs-cclasstrib-modelo" not in ids(xml, "erro"), ids(xml, "erro")


def test_550002_em_nfe_e_aviso_de_transicao_e_nao_erro():
    """A tabela de 30/10/2026 desligou IndNfe no `550002`, sem fim de vigência.

    Nota emitida enquanto o código valia não pode ser reprovada: sem fonte
    primária de rejeição ativa, a desativação sai como aviso de transição.
    """
    xml = quebra(
        ("<CST>000</CST>", "<CST>550</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>550002</cClassTrib>"),
    )
    r = valida_nfe(xml)
    assert r["erros"] == 0, [a["id"] for a in r["achados"] if a["severidade"] == "erro"]
    transicao = [a for a in r["achados"] if a["id"] == "ibs-cclasstrib-modelo-transicao"]
    assert len(transicao) == 1, transicao
    aviso = transicao[0]
    assert aviso["severidade"] == "aviso"
    assert "deixou de ser permitido em NF-e" in aviso["problema"]
    assert "30/10/2026" in aviso["problema"] and "IT 2025.002 v1.71" in aviso["problema"]
    assert "01/10/2026" not in aviso["problema"] + aviso["acao"], (
        "01/10/2026 veio do monitor, não da fonte: não é data de desativação"
    )
    assert aviso["vigencia"]["reavaliar_em"]
    assert "IT 2025.002 v1.71" in aviso["vigencia"]["fonte"]


def test_codigo_fora_do_modelo_continua_erro_apesar_da_transicao():
    """O recorte do 550002 não pode afrouxar a L-04 para os outros códigos."""
    xml = quebra(
        ("<CST>000</CST>", "<CST>200</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>200001</cClassTrib>"),
    )
    assert "ibs-cclasstrib-modelo" in ids(xml, "erro")
    assert "ibs-cclasstrib-modelo-transicao" not in ids(xml)


def test_550002_em_nfce_continua_erro():
    """Em NFC-e o 550002 nunca valeu (IndNfce falso nas duas tabelas).

    A transição é só de NF-e: em NFC-e a regra principal continua reprovando,
    e a de transição — cujo texto fala de NF-e — não pode aparecer.
    """
    xml = quebra(
        ("<mod>55</mod>", "<mod>65</mod>"),
        ("<CST>000</CST>", "<CST>550</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>550002</cClassTrib>"),
    )
    achado = [a for a in achados(xml, "erro") if a["id"] == "ibs-cclasstrib-modelo"]
    assert achado, ids(xml, "erro")
    assert "modelo 65" in achado[0]["detalhe"]
    assert "ibs-cclasstrib-modelo-transicao" not in ids(xml)


def test_todo_codigo_excluido_tem_regra_que_cuida_dele():
    """`exceto` sem regra irmã com `somente` seria código caindo no vão.

    A irmã precisa cobrir os mesmos modelos em que a exclusão vale — senão o
    código cai no vão justamente no modelo excluído.
    """
    regras = carrega()
    for r in regras:
        for codigo in r.exceto:
            irmas = [
                s for s in regras
                if s.campo == r.campo and codigo in s.somente
                and set(s.modelos or ("55", "65")) >= set(r.exceto_nos_modelos or ("55", "65"))
            ]
            assert irmas, f"{r.id} exclui {codigo} em {r.exceto_nos_modelos} e ninguém o avalia"


def test_410014_deixou_de_exigir_credito_presumido():
    """A publicação de 01/10/2026 desligou IndPermiteCredPres no `410014`.

    Indicador falso veda o subgrupo: o aviso não pode mais pedir
    `gCredPresOper` a quem não o tem.
    """
    xml = quebra(
        ("<CST>000</CST>", "<CST>410</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>410014</cClassTrib>"),
    )
    detalhes = [a["detalhe"] for a in achados(xml) if a["id"] == "ibs-subgrupos-obrigatorios"]
    assert not any("gCredPresOper" in d for d in detalhes), detalhes


# ---- L-05 · subgrupos exigidos pelos indicadores -------------------------

def test_subgrupo_exigido_pela_classificacao_e_acusado_como_aviso():
    """CST 620 é monofásico: a tabela exige gIBSCBSMono, que a fixture não tem."""
    xml = quebra(
        ("<CST>000</CST>", "<CST>620</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>620001</cClassTrib>"),
    )
    achado = [a for a in achados(xml) if a["id"] == "ibs-subgrupos-obrigatorios"]
    assert achado, "a regra de subgrupos deveria ter disparado"
    assert achado[0]["severidade"] == "aviso", (
        "L-05 nasce como aviso: promover a erro exige três XMLs reais sem falso positivo"
    )


def test_l05_traz_data_de_reavaliacao():
    """Regra que ainda não estabilizou precisa dizer quando será revista."""
    regra = next(r for r in carrega() if r.id == "ibs-subgrupos-obrigatorios")
    assert regra.vigencia and regra.vigencia.reavaliar_em


# ---- L-06 · vIBS = vIBSUF + vIBSMun --------------------------------------

def test_vibs_que_nao_soma_as_parcelas_e_reprovado():
    xml = quebra(("<vIBS>0.20</vIBS>", "<vIBS>0.50</vIBS>"))
    achado = [a for a in achados(xml, "erro") if a["id"] == "ibs-vibs-soma-uf-mun"]
    assert achado
    assert "diferença de 0.30" in achado[0]["detalhe"]


def test_vibs_tolera_centavo_de_arredondamento():
    """Arredondamento item a item é fonte conhecida de divergência de centavos."""
    xml = quebra(("<vIBSUF>0.20</vIBSUF>", "<vIBSUF>0.21</vIBSUF>"))
    assert "ibs-vibs-soma-uf-mun" not in ids(xml, "erro")


# ---- L-07 · totais batem com a soma dos itens ----------------------------

def test_total_de_ibs_divergente_e_reprovado():
    xml = quebra(("<vIBS>0.25</vIBS>", "<vIBS>9.99</vIBS>"))
    assert "ibs-totais-conferem-ibs" in ids(xml, "erro")


def test_total_de_cbs_divergente_e_reprovado():
    xml = quebra(("<vCBS>2.25</vCBS>", "<vCBS>9.99</vCBS>"))
    assert "ibs-totais-conferem-cbs" in ids(xml, "erro")


# ---- L-08 · um regime por item -------------------------------------------

def test_dois_regimes_no_mesmo_item_e_reprovado():
    xml = quebra(("</gIBSCBS>", "</gIBSCBS><gIBSCBSMono/>"))
    achado = [a for a in achados(xml, "erro") if a["id"] == "ibs-grupo-exclusivo"]
    assert achado
    assert "gIBSCBSMono" in achado[0]["detalhe"]


# ---- L-09 · CST 620 exige o grupo de monofasia ---------------------------

def test_cst_620_sem_grupo_de_monofasia_e_reprovado():
    xml = quebra(
        ("<CST>000</CST>", "<CST>620</CST>"),
        ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>620001</cClassTrib>"),
    )
    assert "ibs-cst-620-exige-mono" in ids(xml, "erro")


# ---- L-10 · item com IBS/CBS exige o grupo de totais ---------------------

def test_item_com_ibs_e_nota_sem_totais_e_reprovado():
    xml = CORRETA[:CORRETA.index("<IBSCBSTot>")] + CORRETA[CORRETA.index("</IBSCBSTot>") + 12:]
    assert "ibs-totais-presentes" in ids(xml, "erro")


def test_nota_sem_ibs_nenhum_nao_exige_totais():
    """Errar para este lado acusaria toda nota que ainda não implantou IBS/CBS."""
    sem_ibs = (RAIZ / "exemplos" / "nfe-valida.xml").read_text(encoding="utf-8")
    assert "ibs-totais-presentes" not in ids(sem_ibs, "erro")


# ---- L-11 · formato de competApur ----------------------------------------

def test_competencia_fora_do_formato_e_reprovada():
    xml = quebra((
        "<gIBSCBS>",
        "<gAjusteCompet><competApur>agosto/2026</competApur></gAjusteCompet><gIBSCBS>",
    ))
    assert "ibs-competapur-formato" in ids(xml, "erro")


@pytest.mark.parametrize("competencia", [
    "2026-08", "2026-01", "2026-12",
    # o tipo do XSD é xs:gYearMonth, que admite sufixo de fuso. A primeira versão
    # desta regra reprovava estes três — falso positivo achado ao comparar a
    # regra contra o XSD, o mesmo modo de falha que tirou a L-12 do repositório
    "2026-08Z", "2026-08+03:00", "2026-08-03:00",
])
def test_competencia_valida_passa(competencia):
    xml = quebra((
        "<gIBSCBS>",
        f"<gAjusteCompet><competApur>{competencia}</competApur></gAjusteCompet><gIBSCBS>",
    ))
    assert "ibs-competapur-formato" not in ids(xml, "erro")


# ---- L-12 · escala decimal: a regra saiu, o schema cobre -----------------

def test_a_regra_de_escala_decimal_nao_existe_mais():
    """A regra de formato escrita à mão tinha falso positivo; o XSD não tem.

    O tipo TDec1302RTC aceita `0` sozinho. A regra exigia sempre duas casas e
    teria reprovado nota válida. Ficou com o schema, que carrega o padrão real.
    """
    assert "ibs-escala-decimal" not in {r.id for r in carrega()}


@pytest.mark.skipif(not schema.disponivel(), reason="extra [xsd] não instalado")
def test_quem_pega_escala_decimal_errada_e_o_schema():
    # o vBC do IBSCBS, não o do ICMS — a nota tem os dois
    dentro_do_grupo = "<gIBSCBS>\n            <vBC>"
    xml = quebra((dentro_do_grupo + "200.00</vBC>", dentro_do_grupo + "200.0000</vBC>"))
    pegou = [a for a in achados(xml, "erro") if a["grupo"] == "schema"]
    assert pegou, "sem a regra, quem precisa pegar escala errada é o schema"
    assert "200.0000" in pegou[0]["problema"]


# ---- L-13 · enums ---------------------------------------------------------

def test_enum_de_credito_presumido_zfm_fora_do_dominio_e_reprovado():
    """O domínio 0-4 foi conferido no XSD oficial, não extraído de PDF."""
    xml = quebra((
        "</gIBSCBS>",
        "</gIBSCBS><gCredPresIBSZFM><competApur>2026-08</competApur>"
        "<tpCredPresIBSZFM>9</tpCredPresIBSZFM>"
        "<vCredPresIBSZFM>0.00</vCredPresIBSZFM></gCredPresIBSZFM>",
    ))
    assert "ibs-enum-credpres-zfm" in ids(xml, "erro")


@pytest.mark.parametrize("valor", ["0", "1", "2", "3", "4"])
def test_enum_de_credito_presumido_zfm_aceita_o_dominio_do_xsd(valor):
    xml = quebra((
        "</gIBSCBS>",
        f"</gIBSCBS><gCredPresIBSZFM><competApur>2026-08</competApur>"
        f"<tpCredPresIBSZFM>{valor}</tpCredPresIBSZFM>"
        f"<vCredPresIBSZFM>0.00</vCredPresIBSZFM></gCredPresIBSZFM>",
    ))
    assert "ibs-enum-credpres-zfm" not in ids(xml, "erro")


def test_dois_creditos_presumidos_no_mesmo_item_e_reprovado():
    """Segundo choice do grupo, que só o XSD revelou."""
    xml = quebra((
        "</gIBSCBS>",
        "</gIBSCBS><gCredPresOper/><gCredPresIBSZFM/>",
    ))
    assert "ibs-credito-presumido-exclusivo" in ids(xml, "erro")


# ---- L-14 · alíquotas de transição por ano de emissão (aviso) ------------

def test_aliquota_estadual_diferente_vira_aviso():
    xml = quebra(("<pIBSUF>0.10</pIBSUF>", "<pIBSUF>0.15</pIBSUF>"))
    achado = [a for a in achados(xml) if a["id"] == "ibs-aliquota-uf-2026"]
    assert achado and achado[0]["severidade"] == "aviso", "promoção a erro é decisão separada"
    assert "art. 343" in achado[0]["referencia"]


def test_aliquota_de_cbs_diferente_vira_aviso():
    xml = quebra(("<pCBS>0.90</pCBS>", "<pCBS>1.20</pCBS>"))
    achado = [a for a in achados(xml) if a["id"] == "ibs-aliquota-cbs-2026"]
    assert achado and achado[0]["severidade"] == "aviso"


@pytest.mark.parametrize("escrito", ["0.10", "0.1000", "0.1"])
def test_mesma_aliquota_em_outra_escala_nao_gera_aviso(escrito):
    xml = quebra(("<pIBSUF>0.10</pIBSUF>", f"<pIBSUF>{escrito}</pIBSUF>"))
    assert "ibs-aliquota-uf-2026" not in ids(xml)


REGRAS_DE_ALIQUOTA = {
    "ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026",
    "ibs-aliquota-uf-2027-2028", "ibs-aliquota-mun-2027-2028",
    "ibs-aliquota-cbs-2027",
    "ibs-aliquota-mono-uf-2027-2028", "ibs-aliquota-mono-mun-2027-2028",
}

DHEMI_2026 = "<dhEmi>2026-08-08T10:00:00-03:00</dhEmi>"


def nota_de(dhemi: str | None, uf: str = "0.10", mun: str = "0.00", cbs: str = "0.90") -> str:
    """A nota correta com data e alíquotas trocadas em TODOS os itens."""
    assert CORRETA.count(DHEMI_2026) == 1, "a fixture mudou: ajuste DHEMI_2026"
    xml = CORRETA.replace(DHEMI_2026, f"<dhEmi>{dhemi}</dhEmi>" if dhemi is not None else "")
    for de, para in (("<pIBSUF>0.10</pIBSUF>", f"<pIBSUF>{uf}</pIBSUF>"),
                     ("<pIBSMun>0.00</pIBSMun>", f"<pIBSMun>{mun}</pIBSMun>"),
                     ("<pCBS>0.90</pCBS>", f"<pCBS>{cbs}</pCBS>")):
        assert de in xml, f"a fixture mudou: '{de}' não está mais no XML"
        xml = xml.replace(de, para)
    return xml


def aliquota(xml: str) -> list[dict]:
    return [a for a in achados(xml) if a["id"] in REGRAS_DE_ALIQUOTA]


def test_nota_de_2026_com_0_10_passa():
    assert aliquota(nota_de("2026-08-08T10:00:00-03:00")) == []


def test_nota_de_2027_com_0_05_e_0_05_passa():
    """A nota de 2027 não pode receber aviso pela lei de 2026 — o defeito original."""
    xml = nota_de("2027-02-10T09:00:00-03:00", uf="0.05", mun="0.05", cbs="10.40")
    assert aliquota(xml) == []
    assert valida_nfe(xml)["erros"] == 0


def test_nota_de_2027_com_0_10_estadual_gera_aviso():
    xml = nota_de("2027-02-10T09:00:00-03:00", uf="0.10", mun="0.05", cbs="10.40")
    achado = aliquota(xml)
    assert {a["id"] for a in achado} == {"ibs-aliquota-uf-2027-2028"}, achado
    assert all(a["severidade"] == "aviso" for a in achado)
    assert len(achado) == 2, "um por item"
    assert "art. 344" in achado[0]["referencia"]


def test_nota_de_2027_sem_parcela_municipal_gera_aviso():
    xml = nota_de("2027-02-10T09:00:00-03:00", uf="0.05", mun="0.00", cbs="10.40")
    assert {a["id"] for a in aliquota(xml)} == {"ibs-aliquota-mun-2027-2028"}


# ---- CBS de 2027: Res. SF 61/2026 (10,5%) − 0,1 p.p. (art. 347) = 10,4% ------

DHEMI_2027 = "2027-02-10T09:00:00-03:00"


def nota_2027(cbs: str, **trocas: str) -> str:
    """Nota de 2027 com IBS certo; `trocas` substitui trechos do XML."""
    xml = nota_de(DHEMI_2027, uf="0.05", mun="0.05", cbs=cbs)
    for de, para in trocas.values():
        assert de in xml, f"a fixture mudou: '{de}' não está no XML"
        xml = xml.replace(de, para)
    return xml


def ids_de_aliquota(xml: str) -> set[str]:
    return {a["id"] for a in aliquota(xml)}


@pytest.mark.parametrize("cbs", ["10.40", "10.4", "10.4000"])
def test_cbs_2027_com_10_40_passa(cbs):
    assert ids_de_aliquota(nota_2027(cbs)) == set()


@pytest.mark.parametrize("cbs", ["10.50", "0.90", "8.80", "11.30"])
def test_cbs_2027_diferente_de_10_40_gera_aviso(cbs):
    achados_cbs = [a for a in aliquota(nota_2027(cbs)) if a["id"] == "ibs-aliquota-cbs-2027"]
    assert len(achados_cbs) == 2  # um por item da nota
    assert all(a["severidade"] == "aviso" for a in achados_cbs)
    assert "10.40" in achados_cbs[0]["detalhe"]


def test_cbs_2027_vale_so_em_2027():
    """A Res. SF 61/2026 fixa a referência "para o exercício de 2027"."""
    for dhemi in ("2026-12-31T23:59:00-03:00", "2028-01-01T00:00:00-03:00"):
        xml = nota_de(dhemi, uf="0.05", mun="0.05", cbs="8.80")
        assert "ibs-aliquota-cbs-2027" not in ids_de_aliquota(xml), dhemi


def test_cbs_2027_borda_de_fuso_nao_dispara():
    """31/12/2026 23:30 em Brasília, escrito em UTC como 2027: ano em dúvida."""
    xml = nota_de("2027-01-01T02:30:00+00:00", uf="0.05", mun="0.05", cbs="8.80")
    assert ids_de_aliquota(xml) == set()


@pytest.mark.parametrize("trocas", [
    # Simples Nacional / MEI: fora do recorte (CRT ≠ 3)
    {"crt": ("<CRT>3</CRT>", "<CRT>1</CRT>")},
    {"crt": ("<CRT>3</CRT>", "<CRT>4</CRT>")},
    # sem CRT: não se sabe o regime do emitente
    {"crt": ("<CRT>3</CRT>", "")},
    # outra classificação, mesmo do CST 000: fora até leitura própria
    {"ct": ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>000003</cClassTrib>")},
    # alíquota reduzida: a redução proporcional depende da classificação
    {"cst": ("<CST>000</CST>", "<CST>200</CST>"),
     "ct": ("<cClassTrib>000001</cClassTrib>", "<cClassTrib>200028</cClassTrib>")},
    # compra governamental: redutor de 39,7% sem suporte aqui
    {"gov": ("</ide>", "<gCompraGov><tpEnteGov>1</tpEnteGov><pRedutor>39.70</pRedutor>"
                       "<tpOperGov>1</tpOperGov></gCompraGov></ide>")},
    {"gov": ("</gCBS>", "</gCBS><gTribCompraGov><pAliqCBS>6.27</pAliqCBS></gTribCompraGov>")},
    # redução na própria CBS, art. 408, Simples
    {"red": ("<vCBS>", "<gRed><pRedAliq>60.00</pRedAliq><pAliqEfet>4.16</pAliqEfet></gRed><vCBS>")},
    {"t408": ("<vCBS>", "<indTransicao408>1</indTransicao408><vCBS>")},
    {"sn": ("</gIBSCBS>", "</gIBSCBS><gTribSN><gCBSSN><pCBSSN>1.00</pCBSSN></gCBSSN></gTribSN>")},
    # devolução: leva a alíquota da operação original
    {"fin": ("<finNFe>1</finNFe>", "<finNFe>4</finNFe>")},
], ids=["crt1", "crt4", "sem-crt", "000003", "reduzida-200028", "gCompraGov",
        "gTribCompraGov", "gRed", "indTransicao408", "gTribSN", "devolucao"])
def test_cbs_2027_fora_do_recorte_seguro_nao_dispara(trocas):
    """Na dúvida, nenhum: sem forma segura de saber o regime, a regra não olha."""
    assert "ibs-aliquota-cbs-2027" not in ids_de_aliquota(nota_2027("4.16", **trocas))


def test_cbs_2027_a_regra_declara_a_conta_e_as_fontes():
    regra = {r.id: r for r in carrega()}["ibs-aliquota-cbs-2027"]
    assert regra.valores == ("10.40",)
    assert regra.emissao == ("2027-01-01", "2027-12-31")
    assert "61/2026" in regra.vigencia.fonte and "347" in regra.vigencia.fonte
    assert "10,5 − 0,1" in regra.referencia


# ---- IBS monofásico (combustíveis) de 2027–2028: art. 344, par. único, III ----

MONO = (
    "<gIBSCBSMono><gIBSMonoAdValorem><gMonoPadrao><vBCMono>200.00</vBCMono>"
    "<pAliqMonoUF>{uf}</pAliqMonoUF><vIBSMonoUF>0.10</vIBSMonoUF>"
    "<pAliqMonoMun>{mun}</pAliqMonoMun><vIBSMonoMun>0.10</vIBSMonoMun>"
    "<vIBSMono>0.20</vIBSMono></gMonoPadrao></gIBSMonoAdValorem>"
    "<gCBSMonoAdRem><gMonoPadrao><qBCMono>1.0000</qBCMono><adRemCBS>1.00</adRemCBS>"
    "<vCBSMono>1.00</vCBSMono></gMonoPadrao></gCBSMonoAdRem>"
    "<vTotIBSMonoItem>0.20</vTotIBSMonoItem><vTotCBSMonoItem>1.00</vTotCBSMonoItem>"
    "</gIBSCBSMono>"
)


def nota_combustivel(dhemi: str, uf: str, mun: str) -> str:
    import re
    xml = nota_de(dhemi, uf="0.05", mun="0.05", cbs="10.40")
    xml = xml.replace("<CST>000</CST>", "<CST>620</CST>").replace(
        "<cClassTrib>000001</cClassTrib>", "<cClassTrib>620001</cClassTrib>")
    xml, n = re.subn(r"<gIBSCBS>.*?</gIBSCBS>", MONO.format(uf=uf, mun=mun), xml, flags=re.S)
    assert n == 2, "a fixture mudou: esperava dois itens com gIBSCBS"
    return xml


def test_combustivel_2027_com_0_05_e_0_05_passa():
    assert ids_de_aliquota(nota_combustivel(DHEMI_2027, "0.05", "0.05")) == set()


def test_combustivel_2027_fora_de_0_05_gera_aviso_e_cbs_nao_e_conferida():
    """O IBS do combustível é conferido; a CBS monofásica de 2027 é ad rem e
    não tem percentual — nenhuma regra de CBS olha o item."""
    assert ids_de_aliquota(nota_combustivel(DHEMI_2027, "0.10", "0.00")) == {
        "ibs-aliquota-mono-uf-2027-2028", "ibs-aliquota-mono-mun-2027-2028",
    }


def test_combustivel_fora_de_2027_2028_nao_e_conferido():
    for dhemi in ("2026-08-08T10:00:00-03:00", "2029-03-01T10:00:00-03:00"):
        assert ids_de_aliquota(nota_combustivel(dhemi, "0.77", "0.77")) == set(), dhemi


@pytest.mark.parametrize("dhemi,uf", [
    ("2026-12-31T23:59:59-03:00", "0.10"),   # último dia de 2026: lei de 2026
    ("2027-01-01T00:00:00-03:00", "0.05"),   # primeiro dia de 2027: lei de 2027
    ("2028-12-31T12:00:00-03:00", "0.05"),
])
def test_virada_de_ano_em_brasilia_usa_a_data_escrita(dhemi, uf):
    """No fuso de Brasília, a data escrita é a data: 31/12 23:59 -03:00 é 2026,
    mesmo sendo 2027 em UTC."""
    cbs = "0.90" if uf == "0.10" else "10.40"
    assert aliquota(nota_de(dhemi, uf=uf, mun="0.00" if uf == "0.10" else "0.05", cbs=cbs)) == []


def test_2029_fica_sem_regra_de_aliquota():
    """Art. 345 em diante não foi lido: nenhuma regra fala de 2029."""
    assert aliquota(nota_de("2029-03-01T10:00:00-03:00", uf="0.99", mun="0.99")) == []


@pytest.mark.parametrize("dhemi", [None, "", "08/08/2026 10:00", "2026-13-40T10:00:00-03:00"])
def test_nota_sem_data_de_emissao_legivel_nao_gera_achado_de_aliquota(dhemi):
    """Falha aberta: sem data não se sabe qual lei vale, então não se avisa."""
    xml = nota_de(dhemi, uf="0.77", mun="0.77", cbs="7.70")
    assert aliquota(xml) == []


ERRADAS = dict(uf="0.77", mun="0.77", cbs="7.70")


def test_borda_31_12_2026_23_59_em_brasilia_dispara_as_regras_de_2026():
    ids = {a["id"] for a in aliquota(nota_de("2026-12-31T23:59:00-03:00", **ERRADAS))}
    assert ids == {"ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026"}


def test_borda_01_01_2027_00_00_em_brasilia_nao_dispara_as_regras_de_2026():
    """Alíquotas de 2026 numa nota de 2027: quem avisa é a regra de 2027."""
    ids = {a["id"] for a in aliquota(nota_de("2027-01-01T00:00:00-03:00", **ERRADAS))}
    assert ids == {"ibs-aliquota-uf-2027-2028", "ibs-aliquota-mun-2027-2028", "ibs-aliquota-cbs-2027"}


@pytest.mark.parametrize("dhemi", [
    "2027-01-01T02:30:00+00:00",   # escrito 2027, em Brasília 31/12/2026 23:30
    "2027-01-01T02:59:59Z",        # idem, com Z
    "2026-12-31T23:30:00-05:00",   # escrito 2026, em Brasília 01/01/2027 01:30
    "2026-12-31T23:00:00-04:00",   # escrito 2026, em Brasília 01/01/2027 00:00
])
def test_o_fuso_conta_ano_em_duvida_nao_gera_achado_de_aliquota(dhemi):
    """Se a data escrita e a de Brasília caem em anos diferentes, não se sabe
    qual lei vale: nenhuma regra de ano avisa (na dúvida, nenhum)."""
    assert aliquota(nota_de(dhemi, **ERRADAS)) == []


@pytest.mark.parametrize("dhemi,ids", [
    # outro fuso, mas o mesmo dia em Brasília: a regra do ano roda normalmente
    ("2026-12-31T23:59:00-02:00", {"ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026"}),
    ("2027-01-01T03:00:00Z", {"ibs-aliquota-uf-2027-2028", "ibs-aliquota-mun-2027-2028",
                              "ibs-aliquota-cbs-2027"}),
    ("2026-12-31T21:00:00-04:00", {"ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026"}),
])
def test_o_fuso_conta_mesmo_ano_nos_dois_fusos_dispara(dhemi, ids):
    assert {a["id"] for a in aliquota(nota_de(dhemi, **ERRADAS))} == ids


@pytest.mark.parametrize("dhemi", [
    "2026-12-31T23:00:00-04:00",   # AM, RR, RO, MT, MS: 01/01 00:00 em Brasília
    "2026-12-31T23:59:59-04:00",
    "2026-12-31T22:00:00-05:00",   # AC: 01/01 00:00 em Brasília
    "2026-12-31T23:59:59-05:00",
    "2027-01-01T00:00:00-02:00",   # Noronha: 31/12 23:00 em Brasília
    "2027-01-01T00:59:59-02:00",
])
def test_falso_negativo_aceito_dos_fusos_brasileiros_na_virada(dhemi):
    """Registrado no comentário do YAML: na dúvida, nenhum — mesmo em nota correta
    de fuso brasileiro fora de -03:00 perto da meia-noite."""
    assert aliquota(nota_de(dhemi, **ERRADAS)) == []


@pytest.mark.parametrize("dhemi", [
    "2026-12-31T22:59:59-04:00",   # 23:59:59 em Brasília: ainda 2026
    "2026-12-31T21:59:59-05:00",
    "2027-01-01T01:00:00-02:00",   # 00:00 em Brasília: já 2027
])
def test_fora_da_janela_do_falso_negativo_a_regra_volta_a_olhar(dhemi):
    assert aliquota(nota_de(dhemi, **ERRADAS)) != []


@pytest.mark.parametrize("dhemi", [
    "2026-08-08T10:00:00",          # sem fuso: não é TDateTimeUTC
    "2026-08-08",                   # sem hora
    "2026-08-08T25:00:00-03:00",    # hora inválida
    "2026-08-08T10:00:00-03:00 x",  # lixo depois
])
def test_dhemi_sem_fuso_ou_com_hora_invalida_nao_gera_achado(dhemi):
    assert aliquota(nota_de(dhemi, **ERRADAS)) == []


def test_regras_de_aliquota_tem_periodo_de_emissao():
    for r in carrega():
        if r.id in REGRAS_DE_ALIQUOTA:
            assert r.emissao, f"{r.id} sem período de emissão avisaria a nota do ano errado"


# ---- integridade do conjunto ---------------------------------------------

def test_toda_regra_de_ibs_tem_acao_e_referencia():
    for r in carrega():
        if not r.id.startswith("ibs-"):
            continue
        assert r.acao, f"{r.id} sem ação"
        assert r.referencia, f"{r.id} sem referência à fonte"


# "Rejeição 1025", "MSG 1025", "cStat 1025", "código 1025", em qualquer caixa,
# também com ":", "=", "." ou "nº" entre a palavra e o número ("cStat: 1025",
# "cStat=1025", "Msg. 1025", "Rejeição nº 1025").
# O \b final impede casar o começo de um código maior (cClassTrib 550002).
CODIGO_DE_REJEICAO = re.compile(
    r"(?:rejei[çc][ãa]o|msg|cstat|c[oó]digo)[\s.:=]*(?:n[º°o]\.?)?[\s.:=]*(\d{3,4})\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize("texto,codigos", [
    ("Rejeição 1025", ["1025"]),
    ("rejeicao 539", ["539"]),
    ("MSG 1234", ["1234"]),
    ("Msg 1025", ["1025"]),
    ("cStat 1234", ["1234"]),
    ("CSTAT 225", ["225"]),
    ("código 1234", ["1234"]),
    ("Codigo 1234", ["1234"]),
    ("Rejeicao: 999", ["999"]),
    ("cStat: 1234", ["1234"]),
    ("cStat=1234", ["1234"]),
    ("Rejeição nº 1234", ["1234"]),
    ("Msg. 1234", ["1234"]),
    ("código 550002", []),        # cClassTrib, não código de rejeição
    ("UB14-25", []),
    ("pág. 52", []),
    ("NT 2025.002", []),
    ("códigos 1234", []),
])
def test_padrao_de_codigo_de_rejeicao(texto, codigos):
    assert CODIGO_DE_REJEICAO.findall(texto) == codigos


def test_nenhuma_regra_de_ibs_cita_codigo_de_rejeicao():
    """Nenhum número de rejeição entra sem leitura humana da NT (spec 05 §3).

    Durante a pesquisa, uma extração automatizada do PDF produziu códigos
    inexistentes. Citar número errado é pior que não citar número nenhum.
    """
    # Liberados um a um, depois de leitura humana da página renderizada da NT.
    # Só valem na vigência e nos comentários — nunca em mensagem, ação ou
    # referência, que chegam a quem usa.
    liberados = {"ibs-cclasstrib-modelo-transicao": {"1025"}}  # UB14-25, NT v1.61 pág. 52
    padrao = CODIGO_DE_REJEICAO
    for r in carrega():
        if not r.id.startswith("ibs-"):
            continue
        texto = f"{r.mensagem} {r.acao} {r.referencia}"
        suspeitos = re.findall(padrao, texto)
        assert not suspeitos, f"{r.id} cita código de rejeição para o usuário: {suspeitos}"
        vigencia = f"{r.vigencia.fonte} {r.vigencia.observacao}" if r.vigencia else ""
        nao_liberados = set(re.findall(padrao, vigencia)) - liberados.get(r.id, set())
        assert not nao_liberados, f"{r.id} cita código não liberado na vigência: {nao_liberados}"


def test_as_regras_da_camada_a_estao_todas_presentes():
    esperadas = {
        "ibs-grupo-ausente",
        "ibs-cst-existe", "ibs-cclasstrib-prefixo-cst", "ibs-cclasstrib-existe",
        "ibs-cclasstrib-modelo", "ibs-cclasstrib-modelo-transicao",
        "ibs-subgrupos-obrigatorios", "ibs-vibs-soma-uf-mun",
        "ibs-totais-conferem-ibs", "ibs-totais-conferem-cbs", "ibs-grupo-exclusivo",
        "ibs-cst-620-exige-mono", "ibs-totais-presentes", "ibs-competapur-formato",
        "ibs-enum-credpres-zfm",
        "ibs-credito-presumido-exclusivo",
        "ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026",
        "ibs-aliquota-uf-2027-2028", "ibs-aliquota-mun-2027-2028",
        "ibs-aliquota-cbs-2027",
        "ibs-aliquota-mono-uf-2027-2028", "ibs-aliquota-mono-mun-2027-2028",
    }
    assert {r.id for r in carrega() if r.id.startswith("ibs-")} == esperadas


def test_reavaliacao_de_dezembro_cita_as_fontes_novas():
    """Rodada de 15/12/2026: a UB12-10 segue futura na NT v1.61, e a rejeição de
    cClassTrib × modelo tem fonte (UB14-25) — o 550002 é aviso por outro motivo."""
    regras = {r.id: r for r in carrega()}
    assert "v1.61" in regras["ibs-grupo-ausente"].vigencia.fonte
    transicao = regras["ibs-cclasstrib-modelo-transicao"]
    assert transicao.severidade == "aviso"
    assert "UB14-25" in transicao.vigencia.fonte
    assert "não há fonte primária" not in transicao.vigencia.observacao


# ---- finalidade: as regras de 2027 em diante só olham nota normal ----------

ALIQUOTAS_2026 = dict(uf="0.10", mun="0.00", cbs="0.90")


def com_finalidade(xml: str, fin: str | None) -> str:
    assert xml.count("<finNFe>1</finNFe>") == 1, "a fixture mudou: ajuste finNFe"
    return xml.replace("<finNFe>1</finNFe>", f"<finNFe>{fin}</finNFe>" if fin else "")


@pytest.mark.parametrize("fin", ["2", "3", "4"])
def test_ajuste_complementar_e_devolucao_de_2027_com_aliquota_de_2026_nao_dispara(fin):
    """Devolução de venda de 2026 emitida em janeiro de 2027 leva 0,10 / 0,90."""
    xml = com_finalidade(nota_de("2027-01-15T10:00:00-03:00", **ALIQUOTAS_2026), fin)
    assert aliquota(xml) == []


def test_nota_normal_de_2027_com_aliquota_errada_continua_disparando():
    xml = com_finalidade(nota_de("2027-01-15T10:00:00-03:00", **ALIQUOTAS_2026), "1")
    assert ids_de_aliquota(xml) == {
        "ibs-aliquota-uf-2027-2028", "ibs-aliquota-mun-2027-2028", "ibs-aliquota-cbs-2027",
    }


def test_nota_de_2027_sem_finnfe_nao_dispara():
    xml = com_finalidade(nota_de("2027-01-15T10:00:00-03:00", **ALIQUOTAS_2026), None)
    assert aliquota(xml) == []


@pytest.mark.parametrize("fin,ids_esperados", [
    ("4", set()),
    ("1", {"ibs-aliquota-mono-uf-2027-2028", "ibs-aliquota-mono-mun-2027-2028"}),
])
def test_combustivel_de_2027_segue_a_finalidade(fin, ids_esperados):
    xml = com_finalidade(nota_combustivel(DHEMI_2027, "0.10", "0.00"), fin)
    assert ids_de_aliquota(xml) == ids_esperados


def test_regras_de_2026_continuam_olhando_devolucao():
    """Antes de 2026 não havia IBS/CBS: nota de 2026 não carrega alíquota de
    outro período, e o recorte por finalidade só esconderia erro real."""
    xml = com_finalidade(nota_de("2026-08-08T10:00:00-03:00", **ERRADAS), "4")
    assert ids_de_aliquota(xml) == {"ibs-aliquota-uf-2026", "ibs-aliquota-cbs-2026"}


def test_toda_regra_de_aliquota_de_2027_em_diante_exige_nota_normal():
    for r in carrega():
        if r.id in REGRAS_DE_ALIQUOTA and r.emissao[0] >= "2027-01-01":
            assert ("/ide/finNFe", ("1",)) in r.somente_se, r.id
