"""Testes de escrita JSON/CSV e da CLI."""

import csv
import json

import pytest

from inventario_ti import cli
from inventario_ti.cli import main
from inventario_ti.relatorio import escrever_csv, escrever_json

RELATORIO_FAKE = {
    "gerado_em": "2026-12-07T12:00:00+00:00",
    "versao_relatorio": "1.0",
    "sistema": {
        "hostname": "pc-teste",
        "sistema_operacional": "Linux",
        "cpu_logicos": 8,
        "memoria_total_bytes": 17179869184,
    },
    "rede": {"hostname": "pc-teste", "ips": ["127.0.0.1", "192.168.0.10"]},
    "disco": {"raiz": {"ponto_montagem": "/", "total_bytes": 1000, "usado_percentual": 42.5}},
    "portas": [
        {
            "protocolo": "tcp",
            "endereco": "0.0.0.0",
            "porta": 22,
            "estado": "LISTEN",
            "processo": "sshd",
            "pid": 1234,
        }
    ],
    "processos": [{"pid": 1, "nome": "init", "memoria_percentual": 0.5}],
}


def test_escrever_json_em_tmp_path(tmp_path):
    caminho = escrever_json(RELATORIO_FAKE, tmp_path / "sub" / "relatorio.json")
    assert caminho.exists()
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert dados == RELATORIO_FAKE
    assert dados["sistema"]["hostname"] == "pc-teste"


def test_escrever_csv_em_tmp_path(tmp_path):
    caminho = escrever_csv(RELATORIO_FAKE, tmp_path / "relatorio.csv")
    assert caminho.exists()
    with caminho.open(encoding="utf-8", newline="") as arquivo:
        linhas = list(csv.reader(arquivo))
    assert linhas[0] == ["secao", "chave", "valor"]
    pares = {(linha[0], linha[1]): linha[2] for linha in linhas[1:]}
    assert pares[("sistema", "hostname")] == "pc-teste"
    assert pares[("sistema", "cpu_logicos")] == "8"
    assert pares[("rede", "ips")] == "127.0.0.1; 192.168.0.10"
    assert pares[("disco", "raiz.usado_percentual")] == "42.5"
    assert pares[("portas", "[0].porta")] == "22"
    assert pares[("portas", "[0].processo")] == "sshd"
    assert pares[("gerado_em", "")] == "2026-12-07T12:00:00+00:00"


@pytest.fixture
def cli_com_relatorio_fake(monkeypatch):
    monkeypatch.setattr(
        cli,
        "montar_relatorio",
        lambda incluir_processos=True, limite_processos=10: dict(RELATORIO_FAKE),
    )


def test_cli_formato_json_gera_arquivo(tmp_path, cli_com_relatorio_fake, capsys):
    base = tmp_path / "inventario"
    codigo = main(["--formato", "json", "--saida", str(base)])
    assert codigo == 0
    arquivo = tmp_path / "inventario.json"
    assert arquivo.exists()
    assert not (tmp_path / "inventario.csv").exists()
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    assert dados["sistema"]["hostname"] == "pc-teste"
    assert "inventario.json" in capsys.readouterr().out


def test_cli_formato_ambos_gera_json_e_csv(tmp_path, cli_com_relatorio_fake):
    codigo = main(["--formato", "ambos", "--saida", str(tmp_path / "relatorio")])
    assert codigo == 0
    assert (tmp_path / "relatorio.json").exists()
    assert (tmp_path / "relatorio.csv").exists()


def test_cli_saida_com_extensao_e_ajustada(tmp_path, cli_com_relatorio_fake):
    codigo = main(["--formato", "csv", "--saida", str(tmp_path / "saida.json")])
    assert codigo == 0
    assert (tmp_path / "saida.csv").exists()
    assert not (tmp_path / "saida.json").exists()


def test_cli_resumo_imprime_no_terminal(tmp_path, cli_com_relatorio_fake, capsys):
    codigo = main(
        ["--formato", "json", "--saida", str(tmp_path / "r"), "--resumo"]
    )
    assert codigo == 0
    saida = capsys.readouterr().out
    assert "Resumo do inventário" in saida
    assert "pc-teste" in saida
    assert "22" in saida


def test_cli_sem_processos_repassa_flag(tmp_path, monkeypatch):
    recebido = {}

    def fake_montar(incluir_processos=True, limite_processos=10):
        recebido["incluir_processos"] = incluir_processos
        recebido["limite_processos"] = limite_processos
        return dict(RELATORIO_FAKE)

    monkeypatch.setattr(cli, "montar_relatorio", fake_montar)
    codigo = main(
        [
            "--formato", "json",
            "--saida", str(tmp_path / "r"),
            "--sem-processos",
            "--limite-processos", "3",
        ]
    )
    assert codigo == 0
    assert recebido == {"incluir_processos": False, "limite_processos": 3}


def test_cli_integracao_real_gera_json_valido(tmp_path):
    """Sem monkeypatch: a CLI real deve gerar um JSON válido nesta máquina."""
    codigo = main(["--formato", "json", "--saida", str(tmp_path / "real")])
    assert codigo == 0
    dados = json.loads((tmp_path / "real.json").read_text(encoding="utf-8"))
    assert dados["sistema"]["hostname"]
    assert isinstance(dados["portas"], list)
    assert isinstance(dados["processos"], list)
