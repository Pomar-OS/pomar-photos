"""Marca ativa do sistema: nomes visíveis e logotipo, lidos de um pacote de marca.

Um pacote é uma pasta (scripts/remote/arquivos/marca/<marca>/) com:
- `nomes`: tabela chave=valor (ex.: finder=Arquivos, finder.genero=mp);
- `logo.svg` (fill=currentColor) e, opcionalmente, `Logo.qml` (o logotipo do menu da barra).
O pacote ativo é instalado por marca/aplicar-marca.sh em /usr/local/share/pomar/marca/<marca>/ e o nome dele fica
em /etc/pomar/marca. Sem pacote, ou sem a chave, valem os nomes do Pomar (o padrão público).

Ambiente (testes): POMAR_MARCA_DIR (pasta do pacote), MARCA (nome do pacote), POMAR_MARCA_BASE e POMAR_MARCA_ARQ.
"""
import os
import re
from pathlib import Path

__version__ = '1.1'

# Os nomes do Pomar (iguais a marca/pomar/nomes; o teste confere). Usados quando a chave falta no pacote ativo.
PADRAO = {
    'arquivos': 'Arquivos', 'arquivos.genero': 'mp',
    'finder': 'Arquivos', 'finder.genero': 'mp',
    'editor': 'Editor de Texto', 'editor.genero': 'm',
    'mail': 'Correio', 'mail.genero': 'm',
    'contatos': 'Contatos', 'contatos.genero': 'm', 'contatos.en': 'Contacts',
    'bilhetes': 'Bilhetes', 'bilhetes.genero': 'm', 'palavras.bilhetes': 'bilhete;',
    'gravador': 'Gravador', 'gravador.genero': 'm', 'palavras.gravador': 'memos de voz;voice memos;', 'gravador.en': 'Recorder',
    'livros': 'Livros', 'livros.genero': 'm', 'palavras.livros': 'livros;leitor;', 'livros.en': 'Books',
    'medidorcores': 'Medidor de Cores', 'medidorcores.genero': 'm', 'medidorcores.en': 'Color Meter',
    'palavras.medidorcores': 'conta-gotas;pipeta;digital color meter;',
    'podcasts': 'Podcasts', 'podcasts.genero': 'm',
    'fontes': 'Fontes', 'fontes.genero': 'fp', 'fontes.en': 'Fonts',
    'stagemanager': 'Palco', 'stagemanager.genero': 'm',
    'launchpad': 'Apps', 'launchpad.genero': 'mp',
    'appstore': 'Loja', 'appstore.genero': 'f',
    'timemachine': 'Backup', 'timemachine.genero': 'm',
    'photobooth': 'Câmera', 'photobooth.genero': 'f',
    'spotlight': 'Busca', 'spotlight.genero': 'f',
    'missioncontrol': 'Janelas', 'missioncontrol.genero': 'fp',
    'sobre': 'Sobre Este Pomar',
    'compartilhar': 'Tossbox', 'compartilhar.genero': 'm', 'compartilhar.en': 'Tossbox',
    'compartilhar.item': 'Tossbox', 'compartilhar.icone': 'tossbox',
    'palavras.compartilhar': 'compartilhar;por perto;aparelhos por perto;',
    'computador': 'computador', 'computador.genero': 'm',
    'maquina': 'computador', 'maquina.genero': 'm',
    'sistema.nome': 'Pomar OS',
    'palavras.timemachine': 'máquina do tempo;cópia de segurança;', 'palavras.photobooth': 'cabine de fotos;efeitos;',
    'palavras.musica': 'biblioteca;',
    'estilo.ajustes': 'com uma janela simples de Ajustes',
}

# Contrações do português: (masculino, feminino, masculino plural, feminino plural). chave.genero=m|f|mp|fp.
_FORMAS = [('o', 'a', 'os', 'as'), ('do', 'da', 'dos', 'das'), ('no', 'na', 'nos', 'nas'),
           ('pelo', 'pela', 'pelos', 'pelas'), ('ao', 'à', 'aos', 'às'), ('deste', 'desta', 'destes', 'destas'),
           ('este', 'esta', 'estes', 'estas'), ('um', 'uma', 'uns', 'umas')]
# qualquer forma serve de chave ({no:x}, {nos:x}, {na:x}...): o gênero e o número vêm da marca
_PREP = {f: formas for formas in _FORMAS for f in formas}
_GENEROS = ('m', 'f', 'mp', 'fp')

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
    """Nome visível: nome('finder') → 'Finder' ou 'Arquivos'."""
    return _fonte(chave).get(chave, padrao if padrao is not None else chave)


def forma(chave):
    """'m', 'f', 'mp' ou 'fp' (chave.genero), do mesmo pacote que deu o nome; valor estranho vale 'm'."""
    g = _fonte(chave).get(chave + '.genero', 'm')
    return g if g in _GENEROS else 'm'


def genero(chave):
    """'m' ou 'f' (sem o número), do mesmo pacote que deu o nome."""
    return forma(chave)[0]


def plural(chave):
    """True se o nome é plural (chave.genero=mp|fp): 'Arquivos', 'Janelas'."""
    return forma(chave).endswith('p')


def com(prep, chave):
    """'no Finder' / 'nos Arquivos' / 'na Loja'; prep: o, do, no, pelo, ao, deste, este, um (ou outra forma)."""
    formas = _PREP.get(prep)
    if not formas:
        return f'{prep} {nome(chave)}'
    return f'{formas[_GENEROS.index(forma(chave))]} {nome(chave)}'


def flex(chave, masculino, feminino, masculino_pl=None, feminino_pl=None):
    """Concordância: flex('timemachine', 'desligado', 'desligada'); no plural, + 's' se não vier a forma."""
    g = forma(chave)
    if g == 'mp':
        return masculino_pl if masculino_pl is not None else masculino + 's'
    if g == 'fp':
        return feminino_pl if feminino_pl is not None else feminino + 's'
    return feminino if g == 'f' else masculino


def texto(modelo):
    """Expande {chave} e {prep:chave}: texto('Entrar {no:timemachine}') → 'Entrar no Time Machine'."""
    def troca(m):
        prep, _, chave = m.group(1).rpartition(':')
        if not prep:
            return nome(chave)
        t = com(prep.lower(), chave)
        return t[:1].upper() + t[1:] if prep[:1].isupper() else t   # {O:x} → 'O Finder' / 'Os Arquivos'
    return re.sub(r'\{([A-Za-zÀà.]+(?::[a-z.]+)?)\}', troca, modelo)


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
