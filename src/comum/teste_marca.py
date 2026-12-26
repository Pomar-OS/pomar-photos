#!/usr/bin/env python3
"""Testes da marca (comum/marca.py e marca/aplicar-marca.sh), com pacotes de mentira e uma raiz falsa.
Nunca toca no /etc nem no /usr de verdade: o aplicar-marca.sh roda com RAIZ=<pasta temporária>.
Uso: python3 teste_marca.py [caminho/do/marca.py] [caminho/do/aplicar-marca.sh]     SO=trecho filtra os casos."""
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from importlib.machinery import SourceFileLoader
from pathlib import Path

AQUI = Path(__file__).resolve().parent
MOD = Path(sys.argv[1] if len(sys.argv) > 1 else AQUI / 'marca.py')
APLICAR = Path(sys.argv[2] if len(sys.argv) > 2 else AQUI.parent / 'marca' / 'aplicar-marca.sh')
REPO_MARCA = AQUI.parent / 'marca'               # pacotes do repositório (ausentes quando instalado)
BASE = Path(tempfile.mkdtemp(prefix='teste-marca-'))
for v in ('MARCA', 'POMAR_MARCA_DIR'):
    os.environ.pop(v, None)
os.environ['POMAR_MARCA_BASE'] = str(BASE / 'instalados')
os.environ['POMAR_MARCA_ARQ'] = str(BASE / 'etc-marca')
m = SourceFileLoader('marca', str(MOD)).load_module()
casos = []


def caso(f):
    casos.append(f)
    return f


SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
       '<rect width="10" height="10" fill="currentColor"/></svg>')


def pacote(nome, texto, logo=True):
    d = BASE / 'instalados' / nome
    d.mkdir(parents=True, exist_ok=True)
    (d / 'nomes').write_text(texto, encoding='utf-8')
    if logo:
        (d / 'logo.svg').write_text(SVG)
    return d


TESTE = 'pacote=teste\nfinder=Navegador\nlaunchpad=Grade\nlaunchpad.genero=f\nsobre=Sobre Este Teste\n'


class ambiente:
    """Troca variáveis de ambiente durante o caso e limpa o cache do módulo."""
    def __init__(self, **amb):
        self.amb = amb

    def __enter__(self):
        self.velho = {k: os.environ.get(k) for k in self.amb}
        for k, v in self.amb.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        m.limpar_cache()

    def __exit__(self, *a):
        for k, v in self.velho.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        m.limpar_cache()


@caso
def sem_pacote_valem_os_nomes_do_pomar():
    with ambiente(MARCA='inexistente'):
        assert m.nome('finder') == 'Arquivos' and m.nome('launchpad') == 'Apps', m.nome('finder')
        assert m.nome('sobre') == 'Sobre Este Pomar' and m.nome('appstore') == 'Loja'
        assert m.nome('timemachine') == 'Backup' and m.nome('photobooth') == 'Câmera'
        assert m.nome('spotlight') == 'Busca' and m.nome('missioncontrol') == 'Janelas'
        assert m.texto('Mostrar {no:finder}') == 'Mostrar nos Arquivos'


@caso
def etc_pomar_marca_escolhe_o_pacote():
    pacote('teste', TESTE)
    (BASE / 'etc-marca').write_text('teste\n')
    try:
        with ambiente():
            assert m.ativa() == 'teste', m.ativa()
            assert m.nome('finder') == 'Navegador' and m.nome('sobre') == 'Sobre Este Teste'
    finally:
        (BASE / 'etc-marca').unlink()


@caso
def ambiente_marca_e_pasta_sobrepoem():
    d = pacote('teste', TESTE)
    with ambiente(MARCA='teste'):
        assert m.nome('finder') == 'Navegador'
    with ambiente(POMAR_MARCA_DIR=str(d), MARCA='pomar'):
        assert m.nome('finder') == 'Navegador', 'POMAR_MARCA_DIR deveria valer mais que MARCA'
    with ambiente(MARCA=str(d)):
        assert m.nome('finder') == 'Navegador', 'MARCA=/caminho/do/pacote não funcionou'
    with ambiente(MARCA='../../etc'):
        assert '/' not in m.ativa() and m.nome('finder') == 'Arquivos'


@caso
def chave_ausente_cai_no_pomar():
    pacote('teste', TESTE)
    with ambiente(MARCA='teste'):
        assert m.nome('timemachine') == 'Backup' and m.genero('timemachine') == 'm'
        assert m.nome('missioncontrol') == 'Janelas' and m.forma('missioncontrol') == 'fp'
        assert m.nome('chave.que.nao.existe', 'x') == 'x' and m.nome('modelo.X', '') == ''


@caso
def genero_vem_do_mesmo_pacote_que_o_nome():
    pacote('teste', TESTE)       # finder sem genero (masculino singular), mas o Pomar tem finder.genero=mp
    with ambiente(MARCA='teste'):
        assert m.genero('finder') == 'm', 'o gênero do Pomar vazou para o nome do pacote'
        assert m.forma('finder') == 'm' and not m.plural('finder'), 'o plural do Pomar vazou para o nome do pacote'
        assert m.texto('Mostrar {no:finder}') == 'Mostrar no Navegador'
        assert m.texto('Organização {do:launchpad}') == 'Organização da Grade'


@caso
def contracoes_e_maiuscula():
    with ambiente(MARCA='inexistente'):
        t = m.texto('{O:timemachine} mantém; {pelo:appstore}; {deste:computador}; {ao:photobooth}; {um:spotlight}')
        assert t == 'O Backup mantém; pela Loja; deste computador; à Câmera; uma Busca', t
        assert m.flex('timemachine', 'desligado', 'desligada') == 'desligado'
        assert m.flex('photobooth', 'desligado', 'desligada') == 'desligada'
        assert m.texto('sem chaves {}') == 'sem chaves {}'


@caso
def plurais_masculino_e_feminino():
    with ambiente(MARCA='inexistente'):
        assert m.forma('finder') == 'mp' and m.genero('finder') == 'm' and m.plural('finder')
        assert m.forma('missioncontrol') == 'fp' and m.genero('missioncontrol') == 'f' and m.plural('missioncontrol')
        assert not m.plural('appstore') and m.forma('appstore') == 'f'
        t = m.texto('{O:finder}; {no:finder}; {do:launchpad}; {pelo:finder}; {ao:launchpad}; {deste:finder}; '
                    '{este:launchpad}; {um:finder}')
        assert t == 'Os Arquivos; nos Arquivos; dos Apps; pelos Arquivos; aos Apps; destes Arquivos; estes Apps; uns Arquivos', t
        t = m.texto('{O:missioncontrol}; {no:missioncontrol}; {do:missioncontrol}; {pela:missioncontrol}; '
                    '{Ao:missioncontrol}; {desta:missioncontrol}; {esta:missioncontrol}; {um:missioncontrol}')
        assert t == 'As Janelas; nas Janelas; das Janelas; pelas Janelas; Às Janelas; destas Janelas; estas Janelas; umas Janelas', t
        # qualquer forma serve de modelo: o gênero e o número vêm da marca
        assert m.texto('{nas:timemachine} / {às:appstore} / {dos:photobooth}') == 'no Backup / à Loja / da Câmera'
        assert m.flex('finder', 'aberto', 'aberta') == 'abertos' and m.flex('missioncontrol', 'aberto', 'aberta') == 'abertas'
        assert m.flex('finder', 'é', 'é', 'são', 'são') == 'são'
        assert m.com('sem', 'finder') == 'sem Arquivos', 'preposição desconhecida deveria passar sem mudar'


@caso
def genero_estranho_vale_masculino_singular():
    pacote('estranho', 'pacote=estranho\nfinder=Navegador\nfinder.genero=x\nlaunchpad=Grades\nlaunchpad.genero=fp\n')
    with ambiente(MARCA='estranho'):
        assert m.forma('finder') == 'm' and m.texto('{no:finder}') == 'no Navegador'
        assert m.texto('{no:launchpad}') == 'nas Grades'


@caso
def marca_apple_continua_igual():
    if not (REPO_MARCA / 'apple' / 'nomes').is_file():
        print('        (sem marca/apple aqui: pulado)')
        return
    with ambiente(MARCA=str(REPO_MARCA / 'apple')):
        t = m.texto('{O:finder}; {no:finder}; {do:launchpad}; {da:appstore}; {no:timemachine}; {ao:missioncontrol}; '
                    '{deste:computador}; {no:spotlight}; {pelo:photobooth}')
        assert t == ('O Finder; no Finder; do Launchpad; da App Store; no Time Machine; ao Mission Control; '
                     'deste Mac; no Spotlight; pelo Photo Booth'), t
        assert not any(m.plural(k) for k in ('finder', 'launchpad', 'appstore', 'timemachine', 'missioncontrol'))
        assert m.nome('sobre') == 'Sobre Este Mac' and m.flex('timemachine', 'desligado', 'desligada') == 'desligado'


@caso
def tabela_ignora_comentarios_e_lixo():
    d = BASE / 'lixo'
    d.mkdir(exist_ok=True)
    (d / 'nomes').write_text('# finder=Comentado\n\n  finder = Com Espaços  \nsem_igual\n=valor\nvazio=\nx=a=b\n',
                             encoding='utf-8')
    t = m.ler_nomes(d / 'nomes')
    assert t == {'finder': 'Com Espaços', 'x': 'a=b'}, t
    assert m.ler_nomes(BASE / 'nao-existe') == {}


@caso
def logotipo_do_pacote_ou_do_pomar():
    d = pacote('teste', TESTE)
    with ambiente(MARCA='teste'):
        assert m.logo() == d / 'logo.svg', m.logo()
    sem = pacote('semlogo', 'pacote=semlogo\n', logo=False)
    pacote('pomar', 'pacote=pomar\n')
    with ambiente(MARCA='semlogo'):
        assert m.logo() == BASE / 'instalados' / 'pomar' / 'logo.svg', m.logo()
    shutil.rmtree(sem)
    shutil.rmtree(BASE / 'instalados' / 'pomar')


@caso
def padrao_igual_ao_pacote_pomar():
    arq = REPO_MARCA / 'pomar' / 'nomes'
    if not arq.is_file():
        arq = Path('/usr/local/share/pomar/marca/pomar/nomes')
    if not arq.is_file():
        print('        (sem marca/pomar/nomes aqui: pulado)')
        return
    t = m.ler_nomes(arq)
    dif = {k: (v, t.get(k)) for k, v in m.PADRAO.items() if t.get(k) != v}
    assert not dif, f'PADRAO e pomar/nomes diferem: {dif}'


@caso
def pacotes_do_repositorio_completos():
    """Todo nome de app tem gênero e todo pacote tem logo.svg com currentColor."""
    achou = 0
    for d in sorted(p for p in REPO_MARCA.glob('*') if (p / 'nomes').is_file()):
        achou += 1
        t = m.ler_nomes(d / 'nomes')
        assert (d / 'logo.svg').is_file(), f'{d.name}: falta logo.svg'
        assert 'currentColor' in (d / 'logo.svg').read_text(), f'{d.name}: logo.svg sem currentColor'
        pq = d / 'logo-pequeno.svg'          # opcional: variante da barra (14-24 px)
        assert not pq.exists() or 'currentColor' in pq.read_text(), f'{d.name}: logo-pequeno.svg sem currentColor'
        for k in ('arquivos', 'finder', 'launchpad', 'appstore', 'timemachine', 'photobooth', 'sobre', 'computador'):
            assert k in t, f'{d.name}: falta {k}'
            assert k == 'sobre' or t.get(k + '.genero') in ('m', 'f', 'mp', 'fp'), f'{d.name}: falta {k}.genero'
        assert t.get('pacote') == d.name, f'{d.name}: pacote={t.get("pacote")}'
    if not achou:
        print('        (sem pacotes do repositório aqui: pulado)')


def nomes_do_pacote(pac):
    """As chaves compartilhar* do arquivo nomes de um pacote do repositório ({} se o pacote não está aqui)."""
    f = REPO_MARCA / pac / 'nomes'
    if not f.is_file():
        return {}
    linhas = (l.split('=', 1) for l in f.read_text().splitlines() if '=' in l and not l.startswith('#'))
    return {k.strip(): v.strip() for k, v in linhas if k.strip().startswith('compartilhar')}


@caso
def compartilhar_tossbox_por_marca():
    """O Tossbox: o nome oficial e o ícone dele no Pomar; os outros pacotes do repositório podem trocar o nome e o
    ícone, e um ícone próprio do pacote (apps/) tem de ser desenhado por nós."""
    with ambiente(MARCA=None, POMAR_MARCA_DIR=None):
        assert m.nome('compartilhar') == 'Tossbox' and m.nome('compartilhar.en') == 'Tossbox'
        assert m.nome('compartilhar.icone') == 'tossbox' and m.nome('compartilhar.item') == 'Tossbox'
    for d in sorted(p for p in REPO_MARCA.iterdir() if p.is_dir() and p.name != 'pomar') if REPO_MARCA.is_dir() else []:
        n = nomes_do_pacote(d.name)
        if 'compartilhar' not in n:
            continue
        with ambiente(MARCA=str(d)):
            assert m.nome('compartilhar') == n['compartilhar'], (d.name, m.nome('compartilhar'))
            assert m.nome('compartilhar.item') == n.get('compartilhar.item', n['compartilhar']), d.name
            ic = m.nome('compartilhar.icone')
            assert ic == n.get('compartilhar.icone', 'tossbox'), (d.name, ic)
            if ic.startswith('/usr/local/share/pomar/marca/atual/apps/'):
                svg = d / 'apps' / Path(ic).name
                assert svg.is_file(), f'falta {svg}'
                assert 'desenho nosso' in svg.read_text(), f'{svg}: o ícone tem de ser desenhado por nós'


@caso
def atalho_do_tossbox_tem_nome_icone_e_palavras_da_marca():
    d = AQUI.parent / 'compartilhar' / 'tossbox.desktop'
    if not d.is_file():
        print('        (sem compartilhar/tossbox.desktop aqui: pulado)')
        return
    pacotes = [('pomar', 'Tossbox', 'tossbox')]
    for p in sorted(REPO_MARCA.iterdir()) if REPO_MARCA.is_dir() else []:
        n = nomes_do_pacote(p.name)
        if p.name != 'pomar' and 'compartilhar' in n:
            pacotes.append((p.name, n['compartilhar'], n.get('compartilhar.icone', 'tossbox')))
    for pac, nome, icone in pacotes:
        if not (REPO_MARCA / pac / 'nomes').is_file():
            continue
        r = raiz_falsa()
        shutil.copy(d, r / 'usr/local/share/applications/tossbox.desktop')
        aplicar(r, REPO_MARCA / pac, '--so', 'nomes')
        t = (r / 'usr/local/share/applications/tossbox.desktop').read_text()
        assert f'\nName={nome}\n' in t and f'\nIcon={icone}\n' in t, t
        assert 'Exec=macbook-compartilhar %F' in t and 'StartupWMClass=Tossbox' in t, t
        assert 'Keywords=' in t and 'tossbox;localsend;' in t, t


# ---------------------------------------------------------------- aplicar-marca.sh numa raiz falsa
def raiz_falsa():
    r = BASE / 'raiz'
    shutil.rmtree(r, ignore_errors=True)
    (r / 'usr/lib').mkdir(parents=True)
    (r / 'usr/lib/os-release').write_text(
        'PRETTY_NAME="Ubuntu 24.04.5 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\nVERSION="24.04.5 LTS (Noble Numbat)"\n'
        'VERSION_CODENAME=noble\nID=ubuntu\nID_LIKE=debian\nUBUNTU_CODENAME=noble\n')
    (r / 'etc/default/grub.d').mkdir(parents=True)
    (r / 'etc/os-release').symlink_to('../usr/lib/os-release')
    ap = r / 'usr/local/share/applications'
    ap.mkdir(parents=True)
    (ap / 'macbook-timemachine.desktop').write_text(
        '[Desktop Entry]\nName=Backup\nX-Pomar-Nome=timemachine\nExec=x\nActions=entrar;b;\n\n'
        '[Desktop Action entrar]\nName=Entrar no Backup\nX-Pomar-Nome=Entrar {no:timemachine}\n\n'
        '[Desktop Action b]\nName=Fazer Backup Agora\n', encoding='utf-8')
    (ap / 'outro.desktop').write_text('[Desktop Entry]\nName=Outro\n')
    return r


def aplicar(raiz, *args, ok=True):
    if not APLICAR.is_file():
        raise FileNotFoundError(APLICAR)
    amb = {k: v for k, v in os.environ.items() if not k.startswith(('POMAR_', 'MARCA'))}
    amb['RAIZ'] = str(raiz)
    r = subprocess.run(['bash', str(APLICAR), *map(str, args)], capture_output=True, text=True, env=amb, timeout=120)
    if ok:
        assert r.returncode == 0, r.stdout + r.stderr
    return r


def novo_pacote(nome, texto):
    d = BASE / ('pac-' + nome)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    (d / 'nomes').write_text(texto, encoding='utf-8')
    (d / 'logo.svg').write_text(SVG)
    return d


def pacote_sistema():
    return novo_pacote('sis', 'pacote=sis\nsistema.nome=Pomar OS\nsistema.versao=1.0\ngrub.distribuidor=Pomar OS\n'
                              'timemachine=Backup\ntimemachine.genero=m\n')


def pacote_sem_sistema():
    return novo_pacote('classico', 'pacote=classico\ntimemachine=Máquina do Tempo\ntimemachine.genero=f\n')


def retrato(r):
    return {str(p): (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
            for p in r.rglob('*')}


@caso
def aplicar_instala_pacote_e_escreve_etc():
    r = raiz_falsa()
    aplicar(r, pacote_sistema())
    assert (r / 'etc/pomar/marca').read_text().strip() == 'sis'
    assert (r / 'usr/local/share/pomar/marca/sis/nomes').is_file()
    assert os.readlink(r / 'usr/local/share/pomar/marca/atual') == 'sis'


@caso
def aplicar_os_release_so_nome_e_volta():
    r = raiz_falsa()
    aplicar(r, pacote_sistema())
    os_ = r / 'etc/os-release'
    assert not os_.is_symlink(), 'os-release continuou link'
    t = os_.read_text().split('\n')
    for linha in ('NAME="Pomar OS"', 'PRETTY_NAME="Pomar OS 1.0 (Ubuntu 24.04.5 LTS)"', 'ID=ubuntu', 'ID_LIKE=debian',
                  'VERSION_ID="24.04"', 'VERSION_CODENAME=noble', 'UBUNTU_CODENAME=noble'):
        assert linha in t, f'falta {linha}: {t}'
    assert (r / 'usr/lib/os-release').read_text().startswith('PRETTY_NAME="Ubuntu'), 'mexeu no do base-files'
    kcm = (r / 'etc/xdg/kcm-about-distrorc').read_text()
    assert 'Name=Pomar OS' in kcm and 'Variant=Ubuntu 24.04.5 LTS (Noble Numbat)' in kcm, kcm
    assert 'pomar-marca --so sistema' in (r / 'etc/apt/apt.conf.d/99pomar-marca').read_text()
    # pacote sem sistema.*: tudo volta ao original do Ubuntu
    aplicar(r, pacote_sem_sistema())
    assert os_.is_symlink() and os.readlink(os_) == '../usr/lib/os-release', 'o link original não voltou'
    assert not (r / 'etc/xdg/kcm-about-distrorc').exists() and not (r / 'etc/apt/apt.conf.d/99pomar-marca').exists()


@caso
def aplicar_nao_troca_os_release_de_outro():
    r = raiz_falsa()
    os_ = r / 'etc/os-release'
    os_.unlink()
    os_.write_text('NAME="Feito à mão"\n')
    aplicar(r, pacote_sem_sistema())
    assert not os_.is_symlink() and os_.read_text() == 'NAME="Feito à mão"\n', 'trocou um os-release que não é nosso'


@caso
def aplicar_grub_so_no_grub_mkconfig():
    r = raiz_falsa()
    aplicar(r, pacote_sistema())
    cfg = r / 'etc/default/grub.d/97-marca.cfg'
    ler = 'set -a; . "$1"; printf %s "${GRUB_DISTRIBUTOR:-}"'
    fora = subprocess.run(['sh', '-c', ler, 'x', str(cfg)], capture_output=True, text=True).stdout
    dentro = subprocess.run(['sh', '-c', 'pkgdatadir=/usr/share/grub; ' + ler, 'x', str(cfg)],
                            capture_output=True, text=True).stdout
    assert fora == '' and dentro == 'Pomar OS', (fora, dentro)
    aplicar(r, pacote_sem_sistema())
    assert not cfg.exists(), 'o GRUB_DISTRIBUTOR ficou com um pacote sem grub.distribuidor'


@caso
def aplicar_nomes_nos_atalhos_por_grupo():
    r = raiz_falsa()
    aplicar(r, pacote_sem_sistema())
    t = (r / 'usr/local/share/applications/macbook-timemachine.desktop').read_text()
    assert 'Name=Máquina do Tempo\n' in t and 'Name=Entrar na Máquina do Tempo\n' in t, t
    assert 'Name=Fazer Backup Agora' in t, 'mexeu num grupo sem X-Pomar-Nome'
    assert (r / 'usr/local/share/applications/outro.desktop').read_text() == '[Desktop Entry]\nName=Outro\n'


@caso
def aplicar_palavras_chaves_novas_units_e_plasmoide():
    r = raiz_falsa()
    ap = r / 'usr/local/share/applications'
    (ap / 'x.desktop').write_text('[Desktop Entry]\nName=Backup\nX-Pomar-Nome=timemachine\nX-Pomar-Name[en]={timemachine}\n'
                                  'Keywords=a;backup;b;\nX-Pomar-Keywords=a;{palavras.timemachine}b;\n', encoding='utf-8')
    u = r / 'usr/local/lib/systemd/user'
    u.mkdir(parents=True)
    (u / 'x.service').write_text('[Unit]\nDescription=Backup: cópias\nX-Pomar-Description={timemachine}: cópias\n'
                                 '\n[Service]\nExecStart=/bin/true\n', encoding='utf-8')
    pl = r / 'usr/share/plasma/plasmoids/br.projeto.menumaca'
    pl.mkdir(parents=True)
    (pl / 'metadata.json').write_text('{"KPlugin": {"Id": "br.projeto.menumaca", "Name": "Menu do Sistema", '
                                      '"Description": "x"}}')
    d = novo_pacote('pal', 'pacote=pal\ntimemachine=Máquina\ntimemachine.genero=f\npalavras.timemachine=máquina;tempo;\n'
                           'plasmoide.menumaca.nome=Menu da Fruta\n')
    aplicar(r, d)
    t = (ap / 'x.desktop').read_text().split('\n')
    assert 'Keywords=a;máquina;tempo;b;' in t and 'Name[en]=Máquina' in t and 'Name=Máquina' in t, t
    assert t.index('Name[en]=Máquina') == t.index('X-Pomar-Name[en]={timemachine}') + 1, 'Name[en] fora do lugar'
    assert 'Description=Máquina: cópias' in (u / 'x.service').read_text()
    import json
    k = json.loads((pl / 'metadata.json').read_text())['KPlugin']
    assert k['Name'] == 'Menu da Fruta' and k['Description'] == 'x', k
    # de novo: nada muda (a linha Name[en] inserida não se repete)
    assert ' 0 arquivo' in aplicar(r, d).stdout


@caso
def aplicar_textos_do_grub_no_idioma_do_sistema():
    import gettext
    r = raiz_falsa()
    (r / 'etc/default/locale').write_text('LANG=pt_BR.UTF-8\n')
    d = pacote_sistema()
    (d / 'grub-textos.pt_BR').write_text('# c\nAdvanced options for %s=Opções avançadas do %s\n', encoding='utf-8')
    aplicar(r, d)
    mo = r / 'usr/share/locale/pt_BR@sis/LC_MESSAGES/grub.mo'
    with open(mo, 'rb') as f:
        tr = gettext.GNUTranslations(f)
    assert tr.gettext('Advanced options for %s') == 'Opções avançadas do %s', 'grub.mo errado'
    cfg = (r / 'etc/default/grub.d/97-marca.cfg').read_text()
    assert 'export LC_ALL=pt_BR.UTF-8 LANGUAGE=pt_BR@sis' in cfg, cfg
    (r / 'etc/default/locale').write_text('LANG=en_US.UTF-8\n')
    aplicar(r, d)
    assert 'LANGUAGE' not in (r / 'etc/default/grub.d/97-marca.cfg').read_text(), 'traduziu sem o idioma'
    assert not mo.exists(), 'a tradução antiga ficou'


@caso
def aplicar_e_idempotente():
    r = raiz_falsa()
    aplicar(r, pacote_sistema())
    antes = retrato(r)
    saida = aplicar(r, pacote_sistema()).stdout
    depois = retrato(r)
    assert antes == depois, sorted(k for k in set(antes) | set(depois) if antes.get(k) != depois.get(k))[:4]
    assert 'os-release com' not in saida and ' 0 arquivo' in saida, saida


@caso
def aplicar_troca_e_devolve_icones_com_logotipo():
    r = raiz_falsa()
    t = r / 'usr/share/icons/MacTahoe'
    for rel, txt in [('apps/scalable/gnome-disks.svg', '<svg>MACA</svg>'), ('devices/scalable/drive-harddisk.svg', '<svg>HD</svg>'),
                     ('devices/scalable/computer.svg', '<svg>IMAC</svg>'), ('devices/scalable/computer-laptop.svg', '<svg>MB</svg>'),
                     ('places/scalable/start-here.svg', '<svg><path fill="#363636"/></svg>')]:
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / rel).write_text(txt)
    (t / 'apps/scalable/gnome-disk-utility.svg').symlink_to('gnome-disks.svg')
    aplicar(r, REPO_MARCA / 'pomar')
    assert '<svg>HD</svg>' in (t / 'apps/scalable/gnome-disks.svg').read_text()
    assert not (t / 'apps/scalable/gnome-disk-utility.svg').is_symlink()
    assert '<svg>MB</svg>' in (t / 'devices/scalable/computer.svg').read_text()
    inicio = (t / 'places/scalable/start-here.svg').read_text()
    assert '#363636' in inicio and 'MACA' not in inicio and 'currentColor' not in inicio, inicio[:200]
    aplicar(r, REPO_MARCA / 'apple')        # sem arquivo icones: os originais do tema voltam
    assert (t / 'apps/scalable/gnome-disks.svg').read_text() == '<svg>MACA</svg>'
    assert (t / 'apps/scalable/gnome-disk-utility.svg').is_symlink()
    assert (t / 'places/scalable/start-here.svg').read_text() == '<svg><path fill="#363636"/></svg>'
    aplicar(r, REPO_MARCA / 'pomar')
    aplicar(r, '--remover')
    assert (t / 'devices/scalable/computer.svg').read_text() == '<svg>IMAC</svg>'


@caso
def aplicar_recusa_pasta_sem_nomes():
    r = raiz_falsa()
    vazio = BASE / 'vazio'
    vazio.mkdir(exist_ok=True)
    p = aplicar(r, vazio, ok=False)
    assert p.returncode != 0 and 'não é um pacote' in p.stderr, p.stderr
    assert not (r / 'etc/pomar/marca').exists()


def main():
    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    marca: {c.__name__.replace("_", " ")}')
        except Exception as e:
            print(f'FALHA marca: {c.__name__.replace("_", " ")}\n        → {e}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Marca: {ok}/{len(sel)} OK')
    shutil.rmtree(BASE, ignore_errors=True)
    return 0 if ok == len(sel) else 1


if __name__ == '__main__':
    sys.exit(main())
