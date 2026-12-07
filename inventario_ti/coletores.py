"""Coletores de informações do sistema.

Todas as funções públicas retornam apenas tipos serializáveis em JSON
(str, int, float, bool, None, list, dict) e nunca levantam exceção por
falta de privilégio, ausência de comando externo ou arquivo inexistente:
nesses casos retornam ``None``, lista vazia ou o melhor dado disponível.

A implementação usa somente a biblioteca padrão. Se ``psutil`` estiver
instalado, ele é usado como fonte preferencial para memória, interfaces,
portas e processos; sem ele, os fallbacks baseados em ``/proc``, ``ss``,
``netstat``, ``ip`` e ``ps`` assumem.

As funções ``parse_*`` são puras (texto -> dados) para facilitar testes
unitários sem depender da máquina onde o teste roda.
"""

from __future__ import annotations

import getpass
import os
import platform
import re
import shutil
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path

try:  # psutil é opcional
    import psutil  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - depende do ambiente
    psutil = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Parsers puros (testáveis)
# ---------------------------------------------------------------------------

def parse_meminfo(texto: str) -> dict:
    """Extrai memória de um texto no formato de ``/proc/meminfo``.

    Os valores do arquivo estão em kB; aqui são convertidos para bytes.
    Chaves ausentes simplesmente não aparecem no resultado.
    """
    mapa = {
        "MemTotal": "memoria_total_bytes",
        "MemAvailable": "memoria_disponivel_bytes",
        "MemFree": "memoria_livre_bytes",
        "SwapTotal": "swap_total_bytes",
        "SwapFree": "swap_livre_bytes",
    }
    resultado: dict[str, int] = {}
    for linha in texto.splitlines():
        if ":" not in linha:
            continue
        chave, resto = linha.split(":", 1)
        chave = chave.strip()
        if chave not in mapa:
            continue
        m = re.search(r"(\d+)", resto)
        if m:
            resultado[mapa[chave]] = int(m.group(1)) * 1024
    return resultado


def parse_cpuinfo(texto: str) -> dict:
    """Extrai modelo e contagem de CPUs de um texto de ``/proc/cpuinfo``."""
    modelo = None
    processadores = 0
    ids_fisicos: set[tuple[str, str]] = set()
    physical_id = "0"
    core_id = None
    for linha in texto.splitlines():
        if ":" not in linha:
            continue
        chave, valor = [p.strip() for p in linha.split(":", 1)]
        if chave == "processor":
            processadores += 1
            if core_id is not None:
                ids_fisicos.add((physical_id, core_id))
            core_id = None
        elif chave in ("model name", "Model", "cpu model", "Hardware") and modelo is None:
            # "model name" (x86) e "Model"/"Hardware" (ARM) nomeiam a CPU.
            modelo = valor
        elif chave == "physical id":
            physical_id = valor
        elif chave == "core id":
            core_id = valor
    if core_id is not None:
        ids_fisicos.add((physical_id, core_id))
    resultado: dict = {"cpu_modelo": modelo, "cpu_logicos": processadores or None}
    resultado["cpu_fisicos"] = len(ids_fisicos) if ids_fisicos else None
    return resultado


def parse_proc_uptime(texto: str) -> float | None:
    """Extrai o uptime (segundos) do conteúdo de ``/proc/uptime``."""
    partes = texto.strip().split()
    if not partes:
        return None
    try:
        return float(partes[0])
    except ValueError:
        return None


def parse_proc_mounts(texto: str) -> list[dict]:
    """Extrai partições do conteúdo de ``/proc/mounts``."""
    particoes = []
    for linha in texto.splitlines():
        campos = linha.split()
        if len(campos) < 4:
            continue
        dispositivo, ponto, tipo_fs, opcoes = campos[0], campos[1], campos[2], campos[3]
        # /proc/mounts escapa caracteres especiais em octal (\040 = espaço,
        # \011 = tab, \012 = quebra de linha, \134 = barra invertida)
        ponto = re.sub(
            r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), ponto
        )
        particoes.append(
            {
                "dispositivo": dispositivo,
                "ponto_montagem": ponto,
                "tipo_fs": tipo_fs,
                "opcoes": opcoes,
            }
        )
    return particoes


def _extrair_endereco_porta(local: str) -> tuple[str, int | None]:
    """Separa ``endereço:porta`` tratando IPv6 com colchetes ou ``:::``."""
    local = local.strip()
    if ":" not in local:
        return local, None
    endereco, _, porta_txt = local.rpartition(":")
    # remove sufixo de interface, ex.: 127.0.0.53%lo
    endereco = endereco.split("%", 1)[0].strip("[]")
    try:
        porta: int | None = int(porta_txt)
    except ValueError:
        porta = None
    return endereco, porta


def parse_ss_output(texto: str) -> list[dict]:
    """Extrai portas TCP em escuta da saída de ``ss -tln[p]``."""
    portas = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith(("State", "Netid")):
            continue
        campos = linha.split()
        if len(campos) < 4:
            continue
        # Algumas versões do ss prefixam a coluna Netid (tcp/udp).
        desloc = 1 if campos[0].lower() in {"tcp", "udp"} else 0
        if len(campos) < 4 + desloc:
            continue
        estado = campos[desloc]
        if estado.upper() != "LISTEN":
            continue
        endereco, porta = _extrair_endereco_porta(campos[3 + desloc])
        if porta is None:
            continue
        processo = None
        pid = None
        m = re.search(r'users:\(\("([^"]+)",pid=(\d+)', linha)
        if m:
            processo = m.group(1)
            pid = int(m.group(2))
        portas.append(
            {
                "protocolo": "tcp",
                "endereco": endereco,
                "porta": porta,
                "estado": "LISTEN",
                "processo": processo,
                "pid": pid,
            }
        )
    return portas


def parse_netstat_output(texto: str) -> list[dict]:
    """Extrai portas TCP em escuta da saída de ``netstat -tln[p]``."""
    portas = []
    for linha in texto.splitlines():
        campos = linha.split()
        if len(campos) < 6 or not campos[0].startswith("tcp"):
            continue
        if campos[5].upper() != "LISTEN":
            continue
        endereco, porta = _extrair_endereco_porta(campos[3])
        if porta is None:
            continue
        processo = None
        pid = None
        if len(campos) >= 7 and "/" in campos[6]:
            pid_txt, _, nome = campos[6].partition("/")
            processo = nome or None
            try:
                pid = int(pid_txt)
            except ValueError:
                pid = None
        portas.append(
            {
                "protocolo": "tcp",
                "endereco": endereco,
                "porta": porta,
                "estado": "LISTEN",
                "processo": processo,
                "pid": pid,
            }
        )
    return portas


def _hex_para_ipv4(hex_ip: str) -> str:
    """Converte o IPv4 hexadecimal (little-endian) de /proc/net/tcp."""
    try:
        octetos = [int(hex_ip[i : i + 2], 16) for i in (6, 4, 2, 0)]
    except (ValueError, IndexError):
        return hex_ip
    return ".".join(str(o) for o in octetos)


def _hex_para_ipv6(hex_ip: str) -> str:
    """Converte o IPv6 hexadecimal de /proc/net/tcp6."""
    try:
        bruto = bytes.fromhex(hex_ip)
    except ValueError:
        return hex_ip
    # cada grupo de 4 bytes é little-endian
    invertido = b"".join(bruto[i : i + 4][::-1] for i in range(0, 16, 4))
    try:
        return socket.inet_ntop(socket.AF_INET6, invertido)
    except (OSError, ValueError):
        return hex_ip


def parse_proc_net_tcp(texto: str, ipv6: bool = False) -> list[dict]:
    """Extrai portas em escuta (estado ``0A``) de ``/proc/net/tcp[6]``."""
    portas = []
    linhas = texto.splitlines()
    for linha in linhas[1:]:  # pula o cabeçalho
        campos = linha.split()
        if len(campos) < 4:
            continue
        local, estado_hex = campos[1], campos[3]
        if estado_hex.upper() != "0A":  # 0A = LISTEN
            continue
        hex_ip, _, hex_porta = local.partition(":")
        try:
            porta = int(hex_porta, 16)
        except ValueError:
            continue
        endereco = _hex_para_ipv6(hex_ip) if ipv6 else _hex_para_ipv4(hex_ip)
        portas.append(
            {
                "protocolo": "tcp",
                "endereco": endereco,
                "porta": porta,
                "estado": "LISTEN",
                "processo": None,
                "pid": None,
            }
        )
    return portas


def parse_netstat_windows(texto: str) -> list[dict]:
    """Extrai portas TCP em escuta da saída de ``netstat -ano -p TCP`` (Windows).

    Formato: ``TCP    0.0.0.0:135    0.0.0.0:0    LISTENING    1234``.
    O netstat do Windows não traz o nome do processo, apenas o PID.
    """
    portas = []
    for linha in texto.splitlines():
        campos = linha.split()
        if len(campos) < 5 or campos[0].upper() != "TCP":
            continue
        if campos[3].upper() != "LISTENING":
            continue
        endereco, porta = _extrair_endereco_porta(campos[1])
        if porta is None:
            continue
        try:
            pid: int | None = int(campos[4])
        except ValueError:
            pid = None
        portas.append(
            {
                "protocolo": "tcp",
                "endereco": endereco,
                "porta": porta,
                "estado": "LISTEN",
                "processo": None,
                "pid": pid,
            }
        )
    return portas


def parse_vm_stat(texto: str, tamanho_pagina: int) -> dict:
    """Extrai memória da saída de ``vm_stat`` (macOS), em páginas.

    "Disponível" aproxima o que o macOS pode liberar sem swap:
    páginas livres + inativas + especulativas.
    """
    paginas: dict[str, int] = {}
    for linha in texto.splitlines():
        m = re.match(r"Pages ([^:]+):\s+(\d+)\.", linha.strip())
        if m:
            paginas[m.group(1).strip().lower()] = int(m.group(2))
    if not paginas or tamanho_pagina <= 0:
        return {}
    disponivel = (
        paginas.get("free", 0) + paginas.get("inactive", 0) + paginas.get("speculative", 0)
    )
    return {
        "memoria_disponivel_bytes": disponivel * tamanho_pagina,
        "memoria_livre_bytes": paginas.get("free", 0) * tamanho_pagina,
    }


def parse_kern_boottime(texto: str) -> int | None:
    """Extrai o epoch de boot de ``sysctl -n kern.boottime`` (macOS/BSD).

    Formato: ``{ sec = 1765000000, usec = 123456 } ...``.
    """
    m = re.search(r"sec\s*=\s*(\d+)", texto)
    return int(m.group(1)) if m else None


def parse_ip_addr_output(texto: str) -> list[dict]:
    """Extrai interfaces e IPs da saída de ``ip -o addr show``."""
    por_nome: dict[str, dict] = {}
    for linha in texto.splitlines():
        m = re.match(r"\d+:\s+(\S+)\s+inet6?\s+(\S+)", linha.strip())
        if not m:
            continue
        nome = m.group(1).rstrip(":")
        ip = m.group(2).split("/", 1)[0]
        iface = por_nome.setdefault(
            nome, {"nome": nome, "ips": [], "mac": None, "ativa": None}
        )
        if ip not in iface["ips"]:
            iface["ips"].append(ip)
    return [por_nome[nome] for nome in sorted(por_nome)]


def parse_ps_aux(texto: str, limite: int = 10) -> list[dict]:
    """Extrai processos da saída de ``ps aux``, ordenados por %MEM."""
    processos = []
    linhas = texto.splitlines()
    for linha in linhas[1:]:  # pula o cabeçalho
        campos = linha.split(None, 10)
        if len(campos) < 11:
            continue
        usuario, pid_txt, cpu_txt, mem_txt = campos[0], campos[1], campos[2], campos[3]
        comando = campos[10]
        try:
            pid = int(pid_txt)
            cpu = float(cpu_txt)
            mem = float(mem_txt)
        except ValueError:
            continue
        processos.append(
            {
                "pid": pid,
                "nome": comando.split()[0].rsplit("/", 1)[-1],
                "comando": comando,
                "usuario": usuario,
                "cpu_percentual": cpu,
                "memoria_percentual": mem,
            }
        )
    processos.sort(key=lambda p: p["memoria_percentual"], reverse=True)
    return processos[: max(0, limite)]


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------

def _ler_arquivo(caminho: str) -> str | None:
    try:
        return Path(caminho).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def _executar(comando: list[str], timeout: float = 5.0) -> str | None:
    """Executa um comando externo sem shell; retorna stdout ou None."""
    if shutil.which(comando[0]) is None:
        return None
    try:
        resultado = subprocess.run(
            comando, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if resultado.returncode != 0 or not resultado.stdout.strip():
        return None
    return resultado.stdout


def _memoria() -> dict:
    if psutil is not None:
        try:
            vm = psutil.virtual_memory()
            swap = psutil.swap_memory()
            return {
                "memoria_total_bytes": int(vm.total),
                "memoria_disponivel_bytes": int(vm.available),
                "memoria_livre_bytes": int(vm.free),
                "swap_total_bytes": int(swap.total),
                "swap_livre_bytes": int(swap.free),
            }
        except Exception:
            pass
    texto = _ler_arquivo("/proc/meminfo")
    if texto:
        return parse_meminfo(texto)
    # fallback POSIX genérico (macOS/BSD): sysconf
    try:
        pagina = os.sysconf("SC_PAGE_SIZE")
        total = os.sysconf("SC_PHYS_PAGES") * pagina
        livre = os.sysconf("SC_AVPHYS_PAGES") * pagina
        return {"memoria_total_bytes": int(total), "memoria_disponivel_bytes": int(livre)}
    except (ValueError, OSError, AttributeError):
        pass
    if platform.system() == "Darwin":
        return _memoria_macos()
    if platform.system() == "Windows":
        return _memoria_windows()
    return {}


def _memoria_macos() -> dict:
    """Memória no macOS via sysctl (total/página) + vm_stat (disponível)."""
    resultado: dict = {}
    try:
        total_txt = _executar(["sysctl", "-n", "hw.memsize"])
        if total_txt:
            resultado["memoria_total_bytes"] = int(total_txt.strip())
        pagina_txt = _executar(["sysctl", "-n", "hw.pagesize"])
        vm_stat = _executar(["vm_stat"])
        if pagina_txt and vm_stat:
            resultado.update(parse_vm_stat(vm_stat, int(pagina_txt.strip())))
    except (ValueError, OSError):
        return resultado
    return resultado


def _memoria_windows() -> dict:
    """Memória no Windows via GlobalMemoryStatusEx (ctypes, sem dependências)."""
    try:
        import ctypes

        class _MemoriaStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoriaStatus()
        status.dwLength = ctypes.sizeof(_MemoriaStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return {}
        return {
            "memoria_total_bytes": int(status.ullTotalPhys),
            "memoria_disponivel_bytes": int(status.ullAvailPhys),
            "swap_total_bytes": int(status.ullTotalPageFile),
            "swap_livre_bytes": int(status.ullAvailPageFile),
        }
    except Exception:
        return {}


def _uptime_segundos() -> float | None:
    if psutil is not None:
        try:
            boot = psutil.boot_time()
            return max(0.0, datetime.now(timezone.utc).timestamp() - boot)
        except Exception:
            pass
    texto = _ler_arquivo("/proc/uptime")
    if texto:
        return parse_proc_uptime(texto)
    if platform.system() == "Darwin":
        boot_txt = _executar(["sysctl", "-n", "kern.boottime"])
        boot = parse_kern_boottime(boot_txt) if boot_txt else None
        if boot:
            return max(0.0, datetime.now(timezone.utc).timestamp() - boot)
    if platform.system() == "Windows":
        try:
            import ctypes

            ms = ctypes.windll.kernel32.GetTickCount64()  # type: ignore[attr-defined]
            return ms / 1000.0
        except Exception:
            return None
    return None


def _cpu_info() -> dict:
    info: dict = {"cpu_modelo": platform.processor() or None, "cpu_fisicos": None}
    texto = _ler_arquivo("/proc/cpuinfo")
    if texto:
        dados = parse_cpuinfo(texto)
        if dados.get("cpu_modelo"):
            info["cpu_modelo"] = dados["cpu_modelo"]
        info["cpu_fisicos"] = dados.get("cpu_fisicos")
    if psutil is not None:
        try:
            fisicos = psutil.cpu_count(logical=False)
            if fisicos:
                info["cpu_fisicos"] = int(fisicos)
        except Exception:
            pass
    if not info["cpu_modelo"]:
        if platform.system() == "Darwin":
            marca = _executar(["sysctl", "-n", "machdep.cpu.brand_string"])
            if marca:
                info["cpu_modelo"] = marca.strip() or None
        elif platform.system() == "Windows":
            info["cpu_modelo"] = os.environ.get("PROCESSOR_IDENTIFIER") or None
    return info


def _percentual(usado: int | float, total: int | float) -> float | None:
    if not total:
        return None
    return round(usado / total * 100, 2)


# ---------------------------------------------------------------------------
# Coletores públicos
# ---------------------------------------------------------------------------

def coletar_sistema() -> dict:
    """Coleta hostname, SO, CPU, memória, uptime e usuário."""
    memoria = _memoria()
    cpu = _cpu_info()
    total = memoria.get("memoria_total_bytes")
    disponivel = memoria.get("memoria_disponivel_bytes")
    usada_pct = None
    if total and disponivel is not None:
        usada_pct = _percentual(total - disponivel, total)
    try:
        usuario = getpass.getuser()
    except Exception:
        usuario = None
    return {
        "hostname": socket.gethostname(),
        "sistema_operacional": platform.system(),
        "versao_so": platform.release(),
        "detalhe_so": platform.version(),
        "plataforma": platform.platform(),
        "arquitetura": platform.machine(),
        "processador": platform.processor() or cpu.get("cpu_modelo"),
        "cpu_modelo": cpu.get("cpu_modelo"),
        "cpu_logicos": os.cpu_count(),
        "cpu_fisicos": cpu.get("cpu_fisicos"),
        "memoria_total_bytes": total,
        "memoria_disponivel_bytes": disponivel,
        "memoria_livre_bytes": memoria.get("memoria_livre_bytes"),
        "memoria_usada_percentual": usada_pct,
        "swap_total_bytes": memoria.get("swap_total_bytes"),
        "swap_livre_bytes": memoria.get("swap_livre_bytes"),
        "uptime_segundos": _uptime_segundos(),
        "usuario": usuario,
        "python_versao": platform.python_version(),
        "diretorio_home": str(Path.home()),
    }


def _eh_familia_mac(familia) -> bool:
    """True para a família de endereços MAC do psutil (AF_PACKET/AF_LINK)."""
    nome = getattr(familia, "name", None) or str(familia)
    return nome.endswith(("AF_PACKET", "AF_LINK"))


def coletar_rede() -> dict:
    """Coleta hostname, FQDN, IPs e interfaces de rede."""
    hostname = socket.gethostname()
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(hostname, None):
            ips.add(info[4][0])
    except OSError:
        pass

    interfaces: list[dict] = []
    if psutil is not None:
        try:
            enderecos = psutil.net_if_addrs()
            stats = psutil.net_if_stats()
            for nome in sorted(enderecos):
                ips_iface = []
                mac = None
                for addr in enderecos[nome]:
                    if addr.family in (socket.AF_INET, socket.AF_INET6):
                        ips_iface.append(addr.address.split("%", 1)[0])
                    elif getattr(addr, "family", None) is not None and str(
                        addr.family
                    ).endswith("AF_PACKET"):
                        mac = addr.address
                interfaces.append(
                    {
                        "nome": nome,
                        "ips": sorted(set(ips_iface)),
                        "mac": mac,
                        "ativa": bool(stats[nome].isup) if nome in stats else None,
                    }
                )
                ips.update(ips_iface)
        except Exception:
            interfaces = []

    if not interfaces:
        saida = _executar(["ip", "-o", "addr", "show"])
        if saida:
            interfaces = parse_ip_addr_output(saida)
            for iface in interfaces:
                ips.update(iface["ips"])

    if not interfaces:
        try:
            interfaces = [
                {"nome": nome, "ips": [], "mac": None, "ativa": None}
                for _, nome in socket.if_nameindex()
            ]
        except (OSError, AttributeError):
            interfaces = []

    # Não inventa 127.0.0.1: o loopback só entra se alguma fonte o viu.

    try:
        fqdn = socket.getfqdn()
    except OSError:
        fqdn = hostname

    return {
        "hostname": hostname,
        "fqdn": fqdn,
        "ips": sorted(ips),
        "interfaces": interfaces,
    }


def _uso_disco(ponto: str) -> dict:
    try:
        uso = shutil.disk_usage(ponto)
    except OSError:
        return {
            "total_bytes": None,
            "usado_bytes": None,
            "livre_bytes": None,
            "usado_percentual": None,
        }
    return {
        "total_bytes": int(uso.total),
        "usado_bytes": int(uso.used),
        "livre_bytes": int(uso.free),
        "usado_percentual": _percentual(uso.used, uso.total),
    }


# Sistemas de arquivos de discos reais (o restante — tmpfs, proc, erofs de
# imagens de container etc. — é ruído para fins de inventário).
_FS_DISCO_REAL = {
    "ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "ntfs", "ntfs3", "vfat",
    "exfat", "f2fs", "overlay", "apfs", "hfsplus", "ufs", "jfs", "reiserfs",
}

_FS_IGNORAR = {
    "proc", "sysfs", "devpts", "cgroup", "cgroup2", "mqueue", "securityfs",
    "debugfs", "tracefs", "fusectl", "configfs", "pstore", "bpf", "autofs",
    "hugetlbfs", "devtmpfs",
}


def _deduplicar_particoes(particoes: list[dict]) -> list[dict]:
    """Remove bind mounts repetidos do mesmo filesystem.

    Containers e sistemas com bind mounts listam o mesmo dispositivo em
    vários pontos; para inventário, um registro por filesystem (no ponto
    de montagem mais curto) é o que importa.
    """
    por_ponto: dict[str, dict] = {}
    for parte in particoes:
        por_ponto.setdefault(parte["ponto_montagem"], parte)
    por_fs: dict[tuple, dict] = {}
    for parte in por_ponto.values():
        chave = (
            parte.get("dispositivo"),
            parte.get("total_bytes"),
            parte.get("usado_bytes"),
        )
        atual = por_fs.get(chave)
        if atual is None or len(parte["ponto_montagem"]) < len(atual["ponto_montagem"]):
            por_fs[chave] = parte
    return sorted(por_fs.values(), key=lambda p: p["ponto_montagem"])


def _drives_windows() -> list[str]:
    """Lista as unidades do Windows (``C:\\``, ``D:\\``...) sem psutil."""
    listar = getattr(os, "listdrives", None)  # Python 3.12+
    if callable(listar):
        try:
            return list(listar())
        except OSError:
            return []
    import string

    return [
        f"{letra}:\\"
        for letra in string.ascii_uppercase
        if Path(f"{letra}:\\").exists()
    ]


def coletar_disco() -> dict:
    """Coleta uso da raiz e das partições montadas."""
    # No Windows a "raiz" é a unidade atual (ex.: C:\\), não "/".
    ancora = Path.cwd().anchor or "/"
    raiz = {"ponto_montagem": ancora, **_uso_disco(ancora)}
    particoes: list[dict] = []

    if psutil is not None:
        try:
            for parte in psutil.disk_partitions(all=False):
                particoes.append(
                    {
                        "dispositivo": parte.device,
                        "ponto_montagem": parte.mountpoint,
                        "tipo_fs": parte.fstype,
                        **_uso_disco(parte.mountpoint),
                    }
                )
        except Exception:
            particoes = []

    if not particoes and platform.system() == "Windows":
        particoes = [
            {
                "dispositivo": drive,
                "ponto_montagem": drive,
                "tipo_fs": None,
                **_uso_disco(drive),
            }
            for drive in _drives_windows()
        ]

    if not particoes:
        texto = _ler_arquivo("/proc/mounts")
        if texto:
            montadas = parse_proc_mounts(texto)
            # 1ª passada: só discos reais montados em diretórios;
            # se nada sobrar (filesystem exótico), aceita o restante.
            candidatas = [
                p
                for p in montadas
                if p["tipo_fs"] in _FS_DISCO_REAL
                and Path(p["ponto_montagem"]).is_dir()
            ] or [
                p
                for p in montadas
                if p["tipo_fs"] not in _FS_IGNORAR
                and Path(p["ponto_montagem"]).is_dir()
            ]
            particoes = [
                {
                    "dispositivo": parte["dispositivo"],
                    "ponto_montagem": parte["ponto_montagem"],
                    "tipo_fs": parte["tipo_fs"],
                    **_uso_disco(parte["ponto_montagem"]),
                }
                for parte in candidatas
            ]

    particoes = _deduplicar_particoes(particoes)

    if not particoes:
        particoes = [{"dispositivo": None, "tipo_fs": None, **raiz}]

    return {"raiz": raiz, "particoes": particoes}


def coletar_portas() -> list[dict]:
    """Coleta portas TCP em escuta, sem exigir privilégios.

    Ordem das fontes: psutil -> ``ss`` -> ``netstat`` -> ``/proc/net/tcp``.
    Nome/PID do processo só aparecem quando o SO permite vê-los (em geral,
    processos do próprio usuário ou execução com privilégio).
    """
    portas: list[dict] = []

    if psutil is not None:
        try:
            for conn in psutil.net_connections(kind="tcp"):
                if conn.status != psutil.CONN_LISTEN or not conn.laddr:
                    continue
                nome = None
                if conn.pid:
                    try:
                        nome = psutil.Process(conn.pid).name()
                    except Exception:
                        nome = None
                portas.append(
                    {
                        "protocolo": "tcp",
                        "endereco": conn.laddr.ip,
                        "porta": int(conn.laddr.port),
                        "estado": "LISTEN",
                        "processo": nome,
                        "pid": conn.pid,
                    }
                )
        except Exception:
            portas = []

    if not portas:
        for comando in (["ss", "-tlnp"], ["ss", "-tln"]):
            saida = _executar(comando)
            if saida:
                portas = parse_ss_output(saida)
                if portas:
                    break

    if not portas:
        for comando in (["netstat", "-tlnp"], ["netstat", "-tln"]):
            saida = _executar(comando)
            if saida:
                portas = parse_netstat_output(saida)
                if portas:
                    break

    if not portas and platform.system() == "Windows":
        saida = _executar(["netstat", "-ano", "-p", "TCP"])
        if saida:
            portas = parse_netstat_windows(saida)

    if not portas:
        texto4 = _ler_arquivo("/proc/net/tcp")
        if texto4:
            portas.extend(parse_proc_net_tcp(texto4, ipv6=False))
        texto6 = _ler_arquivo("/proc/net/tcp6")
        if texto6:
            portas.extend(parse_proc_net_tcp(texto6, ipv6=True))

    # deduplica por (endereço, porta) e ordena por porta
    unicas: dict[tuple[str, int], dict] = {}
    for porta in portas:
        unicas.setdefault((porta["endereco"], porta["porta"]), porta)
    return sorted(unicas.values(), key=lambda p: (p["porta"], p["endereco"]))


def coletar_processos(limite: int = 10) -> list[dict]:
    """Coleta os principais processos por uso de memória, sem privilégios."""
    limite = max(0, limite)
    if limite == 0:
        return []
    if psutil is not None:
        try:
            # cpu_percent() só é válido a partir da 2ª medição: a 1ª chamada
            # "arma" o contador e sempre retorna 0.0.
            procs = list(psutil.process_iter(["pid", "name", "username"]))
            for proc in procs:
                try:
                    proc.cpu_percent(None)
                except Exception:
                    continue
            import time as _time

            _time.sleep(0.05)
            processos = []
            for proc in procs:
                try:
                    info = proc.info
                    processos.append(
                        {
                            "pid": int(info["pid"]),
                            "nome": info.get("name"),
                            "comando": info.get("name"),
                            "usuario": info.get("username"),
                            "cpu_percentual": round(float(proc.cpu_percent(None) or 0.0), 2),
                            "memoria_percentual": round(
                                float(proc.memory_percent() or 0.0), 2
                            ),
                        }
                    )
                except Exception:
                    continue
            processos.sort(key=lambda p: p["memoria_percentual"], reverse=True)
            return processos[:limite]
        except Exception:
            pass

    saida = _executar(["ps", "aux"])
    if saida:
        return parse_ps_aux(saida, limite=limite)

    # último fallback: /proc/<pid>/comm
    processos = []
    proc_dir = Path("/proc")
    if proc_dir.is_dir():
        for entrada in proc_dir.iterdir():
            if not entrada.name.isdigit():
                continue
            nome = _ler_arquivo(str(entrada / "comm"))
            if nome is None:
                continue
            processos.append(
                {
                    "pid": int(entrada.name),
                    "nome": nome.strip(),
                    "comando": nome.strip(),
                    "usuario": None,
                    "cpu_percentual": None,
                    "memoria_percentual": None,
                }
            )
    processos.sort(key=lambda p: p["pid"])
    return processos[:limite]


def _seguro(funcao, padrao):
    """Executa um coletor isolando a falha. Retorna (valor, erro|None)."""
    try:
        return funcao(), None
    except Exception as exc:  # coleta parcial é melhor que nenhuma
        return padrao, str(exc)


def montar_relatorio(incluir_processos: bool = True, limite_processos: int = 10) -> dict:
    """Monta o relatório completo de inventário.

    Falhas de coleta não abortam o relatório: a seção afetada vem com o
    valor padrão (``{}``/``[]``) e a causa é registrada na chave ``erros``
    (presente apenas quando alguma seção falhou).
    """
    secoes = {
        "sistema": (coletar_sistema, {}),
        "rede": (coletar_rede, {}),
        "disco": (coletar_disco, {}),
        "portas": (coletar_portas, []),
        "processos": (
            (lambda: coletar_processos(limite_processos), [])
            if incluir_processos
            else (lambda: [], [])
        ),
    }
    relatorio: dict = {
        "gerado_em": datetime.now(timezone.utc).isoformat(),
        "versao_relatorio": "1.0",
    }
    erros: dict[str, str] = {}
    for nome, (funcao, padrao) in secoes.items():
        valor, erro = _seguro(funcao, padrao)
        relatorio[nome] = valor
        if erro is not None:
            erros[nome] = erro
    if erros:
        relatorio["erros"] = erros
    return relatorio
