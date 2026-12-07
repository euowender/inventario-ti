"""Testes de robustez multiplataforma e de saída (JSON/CSV/CLI)."""

import csv
import json

import pytest

from inventario_ti import cli, coletores
from inventario_ti.cli import _resolver_saidas, main
from inventario_ti.coletores import (
    _drives_windows,
    _eh_familia_mac,
    coletar_processos,
    montar_relatorio,
    parse_cpuinfo,
    parse_kern_boottime,
    parse_netstat_windows,
    parse_proc_mounts,
    parse_ps_aux,
    parse_ss_output,
    parse_vm_stat,
)
from inventario_ti.relatorio import escrever_csv, escrever_json


def test_parse_cpuinfo_arm_usa_model():
    texto = (
        "processor\t: 0\n"
        "BogoMIPS\t: 108.00\n"
        "Features\t: fp asimd evtstrm\n"
        "CPU implementer\t: 0x41\n"
        "Model\t\t: Raspberry Pi 4 Model B\n"
        "\n"
        "processor\t: 1\n"
    )
    dados = parse_cpuinfo(texto)
    assert dados["cpu_modelo"] == "Raspberry Pi 4 Model B"
    assert dados["cpu_logicos"] == 2


def test_parse_proc_mounts_decodifica_escapes_octais():
    texto = "/dev/sda1 /media/Meu\\040Disco ext4 rw 0 0\n"
    (parte,) = parse_proc_mounts(texto)
    assert parte["ponto_montagem"] == "/media/Meu Disco"


def test_parse_ss_output_com_coluna_netid_e_ignora_nao_listen():
    texto = (
        "Netid State  Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
        "tcp   LISTEN 0      511    127.0.0.1:5432     0.0.0.0:*\n"
        "tcp   ESTAB  0      0      127.0.0.1:5432     127.0.0.1:60000\n"
    )
    portas = parse_ss_output(texto)
    assert len(portas) == 1
    assert portas[0]["porta"] == 5432
    assert portas[0]["estado"] == "LISTEN"


def test_parse_netstat_windows_listening_com_pid():
    texto = (
        "Active Connections\n"
        "\n"
        "  Proto  Local Address          Foreign Address        State           PID\n"
        "  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1234\n"
        "  TCP    [::]:445               [::]:0                 LISTENING       4\n"
        "  TCP    192.168.0.10:51000     93.184.216.34:443      ESTABLISHED     777\n"
    )
    portas = parse_netstat_windows(texto)
    assert [p["porta"] for p in portas] == [135, 445]
    assert portas[0]["pid"] == 1234
    assert portas[1]["endereco"] == "::"
    assert all(p["processo"] is None for p in portas)


def test_parse_vm_stat_calcula_disponivel():
    texto = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free:                               1000.\n"
        "Pages inactive:                           2000.\n"
        "Pages speculative:                         500.\n"
        "Pages wired down:                         3000.\n"
    )
    dados = parse_vm_stat(texto, 16384)
    assert dados["memoria_disponivel_bytes"] == 3500 * 16384
    assert dados["memoria_livre_bytes"] == 1000 * 16384
    assert parse_vm_stat("lixo", 16384) == {}


def test_parse_kern_boottime():
    assert parse_kern_boottime("{ sec = 1765000000, usec = 123 } Tue") == 1765000000
    assert parse_kern_boottime("sem boot") is None


def test_parse_ps_aux_limite_zero_retorna_vazio():
    texto = (
        "USER PID %CPU %MEM VSZ RSS TTY STAT START TIME COMMAND\n"
        "wender 10 1.0 5.0 100 50 ? S 10:00 0:01 /usr/bin/firefox\n"
    )
    assert parse_ps_aux(texto, limite=0) == []
    assert len(parse_ps_aux(texto, limite=1)) == 1


def test_coletar_processos_limite_zero_e_negativo():
    assert coletar_processos(limite=0) == []
    assert coletar_processos(limite=-3) == []


def test_eh_familia_mac_af_packet_e_af_link():
    class Familia:
        def __init__(self, nome):
            self.name = nome

    assert _eh_familia_mac(Familia("AF_PACKET")) is True
    assert _eh_familia_mac(Familia("AF_LINK")) is True
    assert _eh_familia_mac(Familia("AF_INET")) is False
    assert _eh_familia_mac(None) is False


def test_drives_windows_usa_listdrives_quando_disponivel(monkeypatch):
    monkeypatch.setattr(coletores.os, "listdrives", lambda: ["C:\\", "D:\\"], raising=False)
    assert _drives_windows() == ["C:\\", "D:\\"]


def test_montar_relatorio_registra_erros_por_secao(monkeypatch):
    def explode():
        raise RuntimeError("sem permissão")

    monkeypatch.setattr(coletores, "coletar_portas", explode)
    monkeypatch.setattr(coletores, "coletar_sistema", lambda: {"hostname": "pc"})
    monkeypatch.setattr(coletores, "coletar_rede", lambda: {})
    monkeypatch.setattr(coletores, "coletar_disco", lambda: {})
    relatorio = montar_relatorio(incluir_processos=False)
    assert relatorio["portas"] == []
    assert relatorio["erros"]["portas"] == "sem permissão"
    assert "sistema" not in relatorio["erros"]


def test_csv_escapa_formula_de_planilha(tmp_path):
    relatorio = {"sistema": {"hostname": "=cmd|' /C calc'!A0", "usuario": "wender"}}
    caminho = escrever_csv(relatorio, tmp_path / "r.csv")
    with caminho.open(encoding="utf-8", newline="") as arquivo:
        linhas = list(csv.reader(arquivo))
    pares = {(linha[0], linha[1]): linha[2] for linha in linhas[1:]}
    assert pares[("sistema", "hostname")].startswith("'=")
    assert pares[("sistema", "usuario")] == "wender"


def test_escrita_atomica_nao_deixa_temporarios(tmp_path):
    relatorio = {"gerado_em": "x", "sistema": {"hostname": "pc"}}
    escrever_json(relatorio, tmp_path / "r.json")
    escrever_csv(relatorio, tmp_path / "r.csv")
    restantes = sorted(p.name for p in tmp_path.iterdir())
    assert restantes == ["r.csv", "r.json"]
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8")) == relatorio


def test_resolver_saidas_preserva_extensao_desconhecida(tmp_path):
    saidas = _resolver_saidas("ambos", str(tmp_path / "relatorio.v1"))
    assert saidas["json"].name == "relatorio.v1.json"
    assert saidas["csv"].name == "relatorio.v1.csv"
    saidas = _resolver_saidas("json", str(tmp_path / "saida.csv"))
    assert saidas["json"].name == "saida.json"


def test_cli_limite_negativo_e_erro_de_uso(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--limite-processos", "-1"])
    assert exc.value.code == 2


def test_cli_falha_de_escrita_retorna_1_sem_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "montar_relatorio", lambda **kw: {"gerado_em": "x"})

    def falha(relatorio, caminho):
        raise OSError("disco cheio")

    monkeypatch.setattr(cli, "escrever_json", falha)
    codigo = main(["--formato", "ambos", "--saida", str(tmp_path / "r")])
    assert codigo == 1
    capturado = capsys.readouterr()
    assert "disco cheio" in capturado.err
    # O CSV continua sendo gerado mesmo com o JSON falhando.
    assert (tmp_path / "r.csv").exists()
