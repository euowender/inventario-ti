"""Testes dos coletores e dos parsers puros.

Nenhum teste depende de rede externa nem de privilégios: os parsers são
testados com textos fake e os coletores que chamam comandos externos são
testados com monkeypatch.
"""

import json

import pytest

from inventario_ti import coletores
from inventario_ti.coletores import (
    coletar_disco,
    coletar_portas,
    coletar_processos,
    coletar_rede,
    coletar_sistema,
    montar_relatorio,
    parse_cpuinfo,
    parse_ip_addr_output,
    parse_meminfo,
    parse_netstat_output,
    parse_proc_mounts,
    parse_proc_net_tcp,
    parse_proc_uptime,
    parse_ps_aux,
    parse_ss_output,
)


# ---------------------------------------------------------------------------
# Parsers puros
# ---------------------------------------------------------------------------

def test_parse_meminfo_converte_kb_para_bytes():
    texto = (
        "MemTotal:       16384000 kB\n"
        "MemFree:         1024000 kB\n"
        "MemAvailable:    8192000 kB\n"
        "SwapTotal:       2097152 kB\n"
        "SwapFree:        1048576 kB\n"
        "Buffers:          123456 kB\n"
    )
    dados = parse_meminfo(texto)
    assert dados["memoria_total_bytes"] == 16384000 * 1024
    assert dados["memoria_disponivel_bytes"] == 8192000 * 1024
    assert dados["memoria_livre_bytes"] == 1024000 * 1024
    assert dados["swap_total_bytes"] == 2097152 * 1024
    assert dados["swap_livre_bytes"] == 1048576 * 1024


def test_parse_meminfo_texto_vazio():
    assert parse_meminfo("") == {}


def test_parse_cpuinfo_extrai_modelo_e_nucleos():
    texto = (
        "processor\t: 0\n"
        "model name\t: Intel(R) Core(TM) i5-1235U\n"
        "physical id\t: 0\n"
        "core id\t\t: 0\n"
        "\n"
        "processor\t: 1\n"
        "model name\t: Intel(R) Core(TM) i5-1235U\n"
        "physical id\t: 0\n"
        "core id\t\t: 1\n"
    )
    dados = parse_cpuinfo(texto)
    assert dados["cpu_modelo"] == "Intel(R) Core(TM) i5-1235U"
    assert dados["cpu_logicos"] == 2
    assert dados["cpu_fisicos"] == 2


def test_parse_proc_uptime():
    assert parse_proc_uptime("123456.78 987654.32\n") == pytest.approx(123456.78)
    assert parse_proc_uptime("") is None
    assert parse_proc_uptime("abc") is None


def test_parse_proc_mounts():
    texto = (
        "/dev/sda1 / ext4 rw,relatime 0 0\n"
        "proc /proc proc rw,nosuid 0 0\n"
        "/dev/sdb1 /mnt/dados\\040backup xfs rw 0 0\n"
        "linha-invalida\n"
    )
    particoes = parse_proc_mounts(texto)
    assert len(particoes) == 3
    assert particoes[0]["dispositivo"] == "/dev/sda1"
    assert particoes[0]["ponto_montagem"] == "/"
    assert particoes[0]["tipo_fs"] == "ext4"
    assert particoes[2]["ponto_montagem"] == "/mnt/dados backup"


def test_parse_ss_output_com_e_sem_processo():
    texto = (
        "State  Recv-Q Send-Q Local Address:Port  Peer Address:Port Process\n"
        'LISTEN 0      4096   0.0.0.0:22          0.0.0.0:*    users:(("sshd",pid=1234,fd=3))\n'
        "LISTEN 0      511    127.0.0.1:5432      0.0.0.0:*\n"
        "LISTEN 0      4096   [::]:80             [::]:*\n"
        "ESTAB  0      0      10.0.0.2:51000      10.0.0.1:443\n"
    )
    portas = parse_ss_output(texto)
    assert len(portas) == 3
    assert portas[0] == {
        "protocolo": "tcp",
        "endereco": "0.0.0.0",
        "porta": 22,
        "estado": "LISTEN",
        "processo": "sshd",
        "pid": 1234,
    }
    assert portas[1]["porta"] == 5432
    assert portas[1]["processo"] is None
    assert portas[2]["endereco"] == "::"
    assert portas[2]["porta"] == 80


def test_parse_netstat_output():
    texto = (
        "Active Internet connections (only servers)\n"
        "Proto Recv-Q Send-Q Local Address           Foreign Address         State       PID/Program name\n"
        "tcp        0      0 0.0.0.0:22              0.0.0.0:*               LISTEN      1234/sshd\n"
        "tcp6       0      0 :::8080                 :::*                    LISTEN      -\n"
        "tcp        0      0 10.0.0.2:51000          10.0.0.1:443            ESTABLISHED 999/curl\n"
    )
    portas = parse_netstat_output(texto)
    assert len(portas) == 2
    assert portas[0]["porta"] == 22
    assert portas[0]["processo"] == "sshd"
    assert portas[0]["pid"] == 1234
    assert portas[1]["porta"] == 8080
    assert portas[1]["pid"] is None


def test_parse_proc_net_tcp_so_listen_e_decodifica_ip():
    # 0100007F = 127.0.0.1 (little-endian), 0016 = porta 22; 0A = LISTEN
    texto = (
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 0100007F:0016 00000000:0000 0A 00000000:00000000\n"
        "   1: 00000000:1F90 00000000:0000 0A 00000000:00000000\n"
        "   2: 0200A8C0:C350 0100A8C0:01BB 01 00000000:00000000\n"
    )
    portas = parse_proc_net_tcp(texto)
    assert len(portas) == 2
    assert portas[0]["endereco"] == "127.0.0.1"
    assert portas[0]["porta"] == 22
    assert portas[1]["endereco"] == "0.0.0.0"
    assert portas[1]["porta"] == 8080


def test_parse_ip_addr_output_agrupa_por_interface():
    texto = (
        "1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n"
        "2: eth0    inet 192.168.0.10/24 brd 192.168.0.255 scope global eth0\\       valid_lft forever\n"
        "2: eth0    inet6 fe80::1/64 scope link \\       valid_lft forever\n"
    )
    interfaces = parse_ip_addr_output(texto)
    assert [i["nome"] for i in interfaces] == ["eth0", "lo"]
    eth0 = interfaces[0]
    assert eth0["ips"] == ["192.168.0.10", "fe80::1"]


def test_parse_ps_aux_ordena_por_memoria_e_respeita_limite():
    texto = (
        "USER       PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND\n"
        "root         1  0.1  0.5  10000  2000 ?        Ss   10:00   0:01 /sbin/init\n"
        "wender    1234  2.0  8.0 500000 90000 ?        Sl   10:05   1:23 /usr/bin/python3 app.py\n"
        "wender    2345  0.5  3.0 200000 30000 ?        Sl   10:06   0:10 /usr/bin/firefox\n"
    )
    processos = parse_ps_aux(texto, limite=2)
    assert len(processos) == 2
    assert processos[0]["pid"] == 1234
    assert processos[0]["nome"] == "python3"
    assert processos[0]["memoria_percentual"] == 8.0
    assert processos[1]["pid"] == 2345


# ---------------------------------------------------------------------------
# Coletores com monkeypatch (sem depender da máquina)
# ---------------------------------------------------------------------------

def test_coletar_portas_via_ss_com_monkeypatch(monkeypatch):
    saida_ss = (
        "State  Recv-Q Send-Q Local Address:Port  Peer Address:Port\n"
        "LISTEN 0      4096   0.0.0.0:443         0.0.0.0:*\n"
        "LISTEN 0      4096   0.0.0.0:22          0.0.0.0:*\n"
    )
    monkeypatch.setattr(coletores, "psutil", None)
    monkeypatch.setattr(coletores, "_executar", lambda cmd, timeout=5.0: saida_ss)
    monkeypatch.setattr(coletores, "_ler_arquivo", lambda caminho: None)

    portas = coletar_portas()
    assert [p["porta"] for p in portas] == [22, 443]  # ordenado por porta


def test_coletar_portas_fallback_proc_net_tcp(monkeypatch):
    texto_tcp = (
        "  sl  local_address rem_address   st\n"
        "   0: 00000000:0050 00000000:0000 0A\n"
    )
    monkeypatch.setattr(coletores, "psutil", None)
    monkeypatch.setattr(coletores, "_executar", lambda cmd, timeout=5.0: None)
    monkeypatch.setattr(
        coletores,
        "_ler_arquivo",
        lambda caminho: texto_tcp if caminho == "/proc/net/tcp" else None,
    )

    portas = coletar_portas()
    assert len(portas) == 1
    assert portas[0]["porta"] == 80
    assert portas[0]["endereco"] == "0.0.0.0"


def test_deduplicar_particoes_remove_bind_mounts():
    particoes = [
        {"dispositivo": "/dev/sda1", "ponto_montagem": "/", "tipo_fs": "ext4",
         "total_bytes": 1000, "usado_bytes": 400},
        {"dispositivo": "/dev/sda1", "ponto_montagem": "/var/lib/bind", "tipo_fs": "ext4",
         "total_bytes": 1000, "usado_bytes": 400},
        {"dispositivo": "/dev/sdb1", "ponto_montagem": "/dados", "tipo_fs": "xfs",
         "total_bytes": 2000, "usado_bytes": 500},
        {"dispositivo": "/dev/sdb1", "ponto_montagem": "/dados", "tipo_fs": "xfs",
         "total_bytes": 2000, "usado_bytes": 500},
    ]
    resultado = coletores._deduplicar_particoes(particoes)
    assert [p["ponto_montagem"] for p in resultado] == ["/", "/dados"]


def test_coletar_processos_via_ps_com_monkeypatch(monkeypatch):
    saida_ps = (
        "USER       PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND\n"
        "wender    4321  1.0  5.0 100000 50000 ?        Sl   09:00   0:05 editor\n"
    )
    monkeypatch.setattr(coletores, "psutil", None)
    monkeypatch.setattr(coletores, "_executar", lambda cmd, timeout=5.0: saida_ps)

    processos = coletar_processos(limite=5)
    assert len(processos) == 1
    assert processos[0]["nome"] == "editor"


# ---------------------------------------------------------------------------
# Estrutura dos coletores reais (devem funcionar sem privilégios)
# ---------------------------------------------------------------------------

def test_coletar_sistema_estrutura():
    sistema = coletar_sistema()
    for chave in (
        "hostname",
        "sistema_operacional",
        "versao_so",
        "arquitetura",
        "cpu_logicos",
        "memoria_total_bytes",
        "uptime_segundos",
        "python_versao",
    ):
        assert chave in sistema
    assert sistema["hostname"]
    assert sistema["cpu_logicos"] is None or sistema["cpu_logicos"] >= 1
    assert sistema["memoria_total_bytes"] is None or sistema["memoria_total_bytes"] > 0
    json.dumps(sistema)  # serializável


def test_coletar_rede_estrutura():
    rede = coletar_rede()
    assert rede["hostname"]
    assert isinstance(rede["ips"], list) and rede["ips"]
    assert isinstance(rede["interfaces"], list)
    for iface in rede["interfaces"]:
        assert "nome" in iface and "ips" in iface
    json.dumps(rede)


def test_coletar_disco_estrutura():
    disco = coletar_disco()
    assert "raiz" in disco and "particoes" in disco
    raiz = disco["raiz"]
    assert raiz["total_bytes"] is None or raiz["total_bytes"] > 0
    assert raiz["usado_percentual"] is None or 0 <= raiz["usado_percentual"] <= 100
    assert len(disco["particoes"]) >= 1
    json.dumps(disco)


def test_coletar_portas_retorna_lista_serializavel():
    portas = coletar_portas()
    assert isinstance(portas, list)
    for porta in portas:
        assert isinstance(porta["porta"], int)
        assert 0 < porta["porta"] <= 65535
        assert porta["estado"] == "LISTEN"
    json.dumps(portas)


def test_montar_relatorio_estrutura_com_monkeypatch(monkeypatch):
    monkeypatch.setattr(coletores, "coletar_sistema", lambda: {"hostname": "pc-teste"})
    monkeypatch.setattr(coletores, "coletar_rede", lambda: {"ips": ["127.0.0.1"]})
    monkeypatch.setattr(coletores, "coletar_disco", lambda: {"raiz": {}})
    monkeypatch.setattr(coletores, "coletar_portas", lambda: [])
    monkeypatch.setattr(
        coletores, "coletar_processos", lambda limite=10: [{"pid": 1, "nome": "init"}]
    )

    relatorio = montar_relatorio()
    assert set(relatorio) == {
        "gerado_em",
        "versao_relatorio",
        "sistema",
        "rede",
        "disco",
        "portas",
        "processos",
    }
    assert relatorio["sistema"]["hostname"] == "pc-teste"
    assert relatorio["processos"][0]["nome"] == "init"
    json.dumps(relatorio)


def test_montar_relatorio_sem_processos():
    relatorio = montar_relatorio(incluir_processos=False)
    assert relatorio["processos"] == []
    assert relatorio["gerado_em"]
    json.dumps(relatorio)
