"""Marca ativa do sistema: nomes visíveis e logotipo, lidos de um pacote de marca.

Um pacote é uma pasta (scripts/remote/arquivos/marca/<marca>/) com:
- `nomes`: tabela chave=valor (ex.: finder=Celeiro, finder.genero=m);
- `logo.svg` (fill=currentColor) e, opcionalmente, `Logo.qml` (o logotipo do menu da barra).
O pacote ativo é instalado por marca/aplicar-marca.sh em /usr/local/share/pomar/marca/<marca>/ e o nome dele fica
em /etc/pomar/marca. Sem pacote, ou sem a chave, valem os nomes do Pomar (o padrão público).

Ambiente (testes): POMAR_MARCA_DIR (pasta do pacote), MARCA (nome do pacote), POMAR_MARCA_BASE e POMAR_MARCA_ARQ.
"""
import os
import re
from pathlib import Path

__version__ = '1.0'

# Os nomes do Pomar (iguais a marca/pomar/nomes; o teste confere). Usados quando a chave falta no pacote ativo.
PADRAO = {
    'arquivos': 'Celeiro', 'arquivos.genero': 'm',
    'finder': 'Celeiro', 'finder.genero': 'm',
    'editor': 'Editor de Texto', 'editor.genero': 'm',
    'stagemanager': 'Palco', 'stagemanager.genero': 'm',
    'launchpad': 'Colheita', 'launchpad.genero': 'f',
    'appstore': 'Feira', 'appstore.genero': 'f',
    'timemachine': 'Ampulheta', 'timemachine.genero': 'f',
    'photobooth': 'Espelho', 'photobooth.genero': 'm',
    'spotlight': 'Farol', 'spotlight.genero': 'm',
    'missioncontrol': 'Panorama', 'missioncontrol.genero': 'm',
    'sobre': 'Sobre Este Pomar',
    'computador': 'computador', 'computador.genero': 'm',
    'maquina': 'computador', 'maquina.genero': 'm',
    'sistema.nome': 'Pomar OS',
    'palavras.timemachine': 'ampulheta;máquina do tempo;', 'palavras.photobooth': 'espelho;',
    'palavras.musica': 'biblioteca;',
    'estilo.ajustes': 'com uma janela simples de Ajustes',
}

# Contrações do português: (masculino, feminino)
_PREP = {'o': ('o', 'a'), 'do': ('do', 'da'), 'no': ('no', 'na'), 'pelo': ('pelo', 'pela'), 'ao': ('ao', 'à'),
         'deste': ('deste', 'desta'), 'este': ('este', 'esta'), 'um': ('um', 'uma')}

_cache = {}


def base():
    return Path(os.environ.get('POMAR_MARCA_BASE') or '/usr/local/share/pomar/marca')


def ativa():
    """Nome do pacote ativo: $MARCA, ou /etc/pomar/marca, ou 'pomar'."""
    n = os.environ.get('MARCA', '').strip().rstrip('/').rpartition('/')[2]
    if not n:
        try:
            n = Path(os.environ.get('POMAR_MARCA_ARQ') or '/etc/pomar/marca').read_text().split()[0]
        except (OSError, IndexError):
            n = ''
    n = n.replace('/', '').strip('.')
    return n or 'pomar'


def pasta():
    """Pasta do pacote ativo (instalado; ou, rodando do repositório, a pasta irmã em marca/), ou None."""
    d = os.environ.get('POMAR_MARCA_DIR')
    if d:
        return Path(d)
    m = os.environ.get('MARCA', '')
    if '/' in m and (Path(m) / 'nomes').is_file():   # MARCA=/caminho/do/pacote
        return Path(m)
    n = ativa()
    for p in (base() / n, Path(__file__).resolve().parent.parent / 'marca' / n):
        if (p / 'nomes').is_file():
            return p
    return None


def ler_nomes(arq):
    """Lê uma tabela chave=valor; linhas vazias e com # são ignoradas."""
    d = {}
    try:
        texto = Path(arq).read_text(encoding='utf-8')
    except OSError:
        return d
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#') or '=' not in linha:
            continue
        k, _, v = linha.partition('=')
        if k.strip() and v.strip():
            d[k.strip()] = v.strip()
    return d


def nomes():
    """Tabela do pacote ativo (com cache por pasta)."""
    p = pasta()
    chave = str(p)
    if chave not in _cache:
        _cache[chave] = ler_nomes(p / 'nomes') if p else {}
    return _cache[chave]


def _fonte(chave):
    """O dicionário de onde vem o nome: o do pacote, se tiver a chave; senão, o do Pomar."""
    n = nomes()
    return n if chave in n else PADRAO


def nome(chave, padrao=None):
    """Nome visível: nome('finder') → 'Finder' ou 'Celeiro'."""
    return _fonte(chave).get(chave, padrao if padrao is not None else chave)


def genero(chave):
    """'m' ou 'f', do mesmo pacote que deu o nome."""
    return 'f' if _fonte(chave).get(chave + '.genero', 'm') == 'f' else 'm'


def com(prep, chave):
    """'no Finder' / 'no Celeiro'; prep: o, do, no, pelo, ao, deste, este, um."""
    m, f = _PREP.get(prep, (prep, prep))
    return f'{f if genero(chave) == "f" else m} {nome(chave)}'


def flex(chave, masculino, feminino):
    """Concordância: flex('timemachine', 'desligado', 'desligada')."""
    return feminino if genero(chave) == 'f' else masculino


def texto(modelo):
    """Expande {chave} e {prep:chave}: texto('Entrar {no:timemachine}') → 'Entrar no Time Machine'."""
    def troca(m):
        prep, _, chave = m.group(1).rpartition(':')
        if not prep:
            return nome(chave)
        t = com(prep.lower(), chave)
        return t[:1].upper() + t[1:] if prep[:1].isupper() else t   # {O:x} → 'O Finder' / 'O Celeiro'
    return re.sub(r'\{([A-Za-z.]+(?::[a-z.]+)?)\}', troca, modelo)


def logo():
    """Caminho do logotipo (SVG com currentColor) do pacote ativo, ou do Pomar, ou None."""
    for p in (pasta(), base() / 'pomar', Path(__file__).resolve().parent.parent / 'marca' / 'pomar'):
        if p and (p / 'logo.svg').is_file():
            return p / 'logo.svg'
    return None


def limpar_cache():
    _cache.clear()


if __name__ == '__main__':
    import sys
    # `marca.py chave` → o nome; `marca.py --texto 'Entrar {no:timemachine}'`; sem argumento, o pacote ativo
    if len(sys.argv) > 2 and sys.argv[1] == '--texto':
        print(texto(sys.argv[2]))
    elif len(sys.argv) > 1:
        print(nome(sys.argv[1]))
    else:
        print(f'{ativa()} {pasta() or "(sem pacote: nomes do Pomar)"}')
