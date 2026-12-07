# Inventário de TI

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![pytest](https://img.shields.io/badge/testes-pytest-0A9EDC?logo=pytest&logoColor=white)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

CLI em Python 3 que coleta informações de uma estação de trabalho ou servidor e gera um relatório de inventário em **JSON e/ou CSV** — o tipo de levantamento que equipes de suporte e infraestrutura fazem ao receber uma máquina nova, abrir um chamado ou auditar o parque.

Funciona em Linux, macOS e Windows usando **apenas a biblioteca padrão** (o `psutil` é opcional e, quando presente, melhora a coleta). Não exige privilégios de administrador: onde o sistema operacional restringe alguma informação, o relatório traz o melhor dado disponível em vez de falhar — e, se uma seção inteira falhar, a causa fica registrada na chave `erros` do relatório. Os arquivos são escritos de forma atômica (temporário + rename), e o CSV neutraliza células que planilhas interpretariam como fórmula.

## O que é coletado

| Seção | Informações |
|---|---|
| `sistema` | hostname, sistema operacional e versão, arquitetura, modelo da CPU, núcleos lógicos/físicos, memória total/disponível e % de uso, swap, uptime, usuário, versão do Python |
| `rede` | hostname, FQDN, IPs da máquina e interfaces de rede (nome, IPs, MAC e estado quando disponíveis) |
| `disco` | uso da raiz (`/`) e das partições montadas: dispositivo, ponto de montagem, sistema de arquivos, total/usado/livre e % de uso |
| `portas` | portas TCP em escuta (endereço, porta, estado e, quando permitido, processo/PID) |
| `processos` | principais processos por uso de memória (PID, nome, usuário, %CPU e %memória) |

## Requisitos

- Python 3.9 ou superior (testado em 3.12)
- Nenhuma dependência obrigatória
- Opcional: `psutil` para coleta mais rica de memória, interfaces, portas e processos

## Instalação

```bash
git clone https://github.com/euowender/inventario-ti.git
cd inventario-ti

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -e .                 # instala o comando inventario-ti
pip install -e ".[psutil]"       # opcional: coleta aprimorada com psutil
```

Sem instalar, também é possível rodar direto do código-fonte a partir da raiz do projeto:

```bash
python -m inventario_ti --help
```

## Uso

```bash
# Gera relatorio.json e relatorio.csv
python -m inventario_ti --formato ambos --saida relatorio

# Apenas JSON, com resumo legível no terminal
inventario-ti --formato json --saida inventario --resumo

# Apenas CSV (abre bem em planilha para conferência rápida)
inventario-ti --formato csv --saida inventario

# Sem a lista de processos, limitando o relatório
inventario-ti --formato ambos --saida relatorio --sem-processos

# Top 5 processos por memória
inventario-ti --formato json --saida relatorio --limite-processos 5
```

### Opções

| Opção | Descrição | Padrão |
|---|---|---|
| `--formato json\|csv\|ambos` | formato(s) do relatório | `ambos` |
| `--saida CAMINHO` | caminho base de saída (a extensão `.json`/`.csv` é ajustada conforme o formato) | `relatorio_inventario` |
| `--resumo` | imprime um resumo legível do inventário no terminal | desligado |
| `--sem-processos` | não coleta a lista de processos principais | desligado |
| `--limite-processos N` | quantidade máxima de processos no relatório (`0` = nenhum; negativo é erro de uso) | `10` |
| `--versao` | exibe a versão e sai | — |

## Exemplo de saída

Resumo no terminal (`--resumo`):

```text
Resumo do inventário
------------------------------------------------------------
  Gerado em:             2026-12-07T18:05:00+00:00
  Hostname:              pc-suporte-01
  Sistema operacional:   Linux 6.8.0-45-generic
  Arquitetura:           x86_64
  CPU:                   Intel(R) Core(TM) i5-1235U
  Núcleos (lógicos/fís.): 12 / 10
  Memória total:         15.5 GiB
  Memória disponível:    9.2 GiB
  Uptime:                2d 4h 13min
  Usuário:               wender
  IPs:                   127.0.0.1, 192.168.0.10
  Interfaces:            eth0, lo
  Disco (/) livre/total: 120.4 GiB / 238.5 GiB (49.52% usado)
  Portas TCP em escuta (3): 22, 631, 8080
  Processo topo (memória): firefox (pid 2345, 8.4% mem)
```

JSON gerado (resumido — o relatório completo traz todos os campos de cada seção):

```json
{
  "gerado_em": "2026-12-07T18:05:00+00:00",
  "versao_relatorio": "1.0",
  "sistema": {
    "hostname": "pc-suporte-01",
    "sistema_operacional": "Linux",
    "versao_so": "6.8.0-45-generic",
    "arquitetura": "x86_64",
    "cpu_modelo": "Intel(R) Core(TM) i5-1235U",
    "cpu_logicos": 12,
    "cpu_fisicos": 10,
    "memoria_total_bytes": 16642998272,
    "memoria_disponivel_bytes": 9878424780,
    "memoria_usada_percentual": 40.65,
    "uptime_segundos": 187980.0,
    "usuario": "wender",
    "python_versao": "3.12.3"
  },
  "rede": {
    "hostname": "pc-suporte-01",
    "fqdn": "pc-suporte-01.local",
    "ips": ["127.0.0.1", "192.168.0.10"],
    "interfaces": [
      { "nome": "eth0", "ips": ["192.168.0.10"], "mac": null, "ativa": null },
      { "nome": "lo", "ips": ["127.0.0.1"], "mac": null, "ativa": null }
    ]
  },
  "disco": {
    "raiz": {
      "ponto_montagem": "/",
      "total_bytes": 256060514304,
      "usado_bytes": 126789046272,
      "livre_bytes": 129271468032,
      "usado_percentual": 49.52
    },
    "particoes": [
      { "dispositivo": "/dev/sda2", "ponto_montagem": "/", "tipo_fs": "ext4", "total_bytes": 256060514304, "usado_bytes": 126789046272, "livre_bytes": 129271468032, "usado_percentual": 49.52 }
    ]
  },
  "portas": [
    { "protocolo": "tcp", "endereco": "0.0.0.0", "porta": 22, "estado": "LISTEN", "processo": "sshd", "pid": 1234 },
    { "protocolo": "tcp", "endereco": "127.0.0.1", "porta": 631, "estado": "LISTEN", "processo": null, "pid": null }
  ],
  "processos": [
    { "pid": 2345, "nome": "firefox", "usuario": "wender", "cpu_percentual": 3.2, "memoria_percentual": 8.4 }
  ]
}
```

O CSV usa o formato "longo" (`secao,chave,valor`), uma linha por campo, o que acomoda seções com estruturas diferentes sem perder dados:

```csv
secao,chave,valor
gerado_em,,2026-12-07T18:05:00+00:00
sistema,hostname,pc-suporte-01
sistema,cpu_logicos,12
rede,ips,127.0.0.1; 192.168.0.10
portas,[0].porta,22
portas,[0].processo,sshd
```

## Como rodar os testes

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pytest
pip install -e .

pytest -v
```

Os **44 testes** cobrem os parsers puros (com dados fake, incluindo saídas de Windows/macOS/ARM), a estrutura do relatório (incluindo o registro de erros por seção), a escrita atômica em JSON/CSV (em diretórios temporários), o escape de fórmulas no CSV e a CLI de ponta a ponta (incluindo falha de escrita sem traceback). Nenhum teste depende de rede externa ou de privilégios de administrador. O pipeline de verificação é `pip install pytest && pip install -e . && pytest -v` mais um smoke test da CLI (`python -m inventario_ti --formato ambos --saida /tmp/relatorio_smoke --resumo`) — os mesmos passos que um workflow do GitHub Actions executaria em Python 3.11/3.12 (basta criar `.github/workflows/ci.yml` com esses comandos).

## Arquitetura

```text
inventario-ti/
├── inventario_ti/
│   ├── __init__.py      # versão do pacote
│   ├── __main__.py      # entrada para `python -m inventario_ti`
│   ├── coletores.py     # coleta do sistema (funções puras e testáveis)
│   ├── relatorio.py     # escrita em JSON e CSV
│   └── cli.py           # argparse, resumo no terminal e orquestração
├── tests/
│   ├── test_coletores.py
│   ├── test_relatorio.py
│   └── test_robustez.py  # fallbacks Windows/macOS/ARM, CSV seguro, CLI
├── pyproject.toml       # projeto instalável; script `inventario-ti`
└── requirements.txt     # sem dependências obrigatórias (documentado)
```

Em `coletores.py`, cada fonte de dados tem um parser puro (`parse_meminfo`, `parse_ss_output`, `parse_proc_net_tcp`, `parse_ps_aux` etc.) que transforma texto em dados — isso torna a lógica testável sem depender da máquina. Os coletores públicos (`coletar_sistema`, `coletar_rede`, `coletar_disco`, `coletar_portas`, `coletar_processos`) combinam esses parsers com fallbacks em cadeia:

- **Portas TCP:** `psutil` → `ss` → `netstat` (Unix) → `netstat -ano` (Windows) → leitura de `/proc/net/tcp[6]`
- **Memória:** `psutil` → `/proc/meminfo` → `os.sysconf` → `vm_stat` + `sysctl` (macOS) → `GlobalMemoryStatusEx` via ctypes (Windows)
- **CPU/uptime:** `psutil` → `/proc/cpuinfo` (x86 e ARM) e `/proc/uptime` → `sysctl machdep.cpu.brand_string`/`kern.boottime` (macOS) → `PROCESSOR_IDENTIFIER`/`GetTickCount64` (Windows)
- **Rede:** `psutil` (MAC via `AF_PACKET`/`AF_LINK`) → `ip -o addr` → `socket.if_nameindex` + resolução do hostname
- **Disco:** `psutil` → unidades do Windows (`os.listdrives`) → `/proc/mounts` + `shutil.disk_usage`; a "raiz" é a âncora do sistema (`/` no POSIX, `C:\` no Windows)
- **Processos:** `psutil` (com medição de CPU em duas passadas) → `ps aux` → `/proc/<pid>/comm`

`montar_relatorio()` reúne as seções com carimbo de data/hora (UTC) e isola falhas: se uma coleta falhar, as demais continuam, o relatório ainda é gerado e a causa aparece na chave `erros` (só presente quando algo falhou).

## Limitações

- **Portas e processos de outros usuários:** sem privilégios, alguns sistemas só exibem o processo/PID das portas do próprio usuário (ou de nenhum). Nesses casos `processo` e `pid` vêm como `null`, mas endereço e porta continuam corretos. Rodar com `sudo`/`root` completa essas informações.
- **Serviços do sistema:** a lista de serviços (systemd/Windows Services) não é coletada; o relatório traz os processos principais, que cobrem a maior parte da necessidade de inventário sem exigir privilégios.
- **CPU física e MAC:** núcleos físicos e endereço MAC dependem da fonte disponível (`psutil` ou `/proc/cpuinfo`); sem ela, podem vir como `null`.
- **Windows/macOS:** sistema, rede, disco, portas e processos têm fallbacks próprios (ver Arquitetura), mas alguns dados ficam mais completos com o `psutil` instalado — por exemplo, o nome do processo das portas no Windows (o `netstat -ano` só traz o PID) e a lista de processos no Windows/macOS sem psutil (sem fonte equivalente ao `ps aux`, a seção pode vir vazia).
- O relatório é um retrato instantâneo da máquina no momento da execução — ele não monitora mudanças ao longo do tempo.

## Licença

MIT — sinta-se livre para usar, estudar e adaptar.
