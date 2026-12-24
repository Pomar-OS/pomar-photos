#!/usr/bin/env python3
"""Fotos: biblioteca de fotos e vídeos no estilo do app Fotos do macOS.

- A biblioteca é uma varredura de pastas (padrão: a pasta Imagens do usuário), sem copiar nada.
  MACBOOK_FOTOS_PASTAS=pasta1:pasta2 troca as pastas (testes).
- Índice em ~/.cache/macbook-fotos/indice.sqlite3: data do EXIF (DateTimeOriginal) ou do arquivo, dimensões,
  câmera; incremental por mtime e tamanho. Miniaturas de 256 px no mesmo cache, carregadas só quando visíveis,
  num QThreadPool. Vídeos (mp4/mov) com quadro do ffmpeg e duração.
- Barra lateral: Biblioteca (Anos | Meses | Dias | Todas as Fotos), Memórias, Favoritas, Importações, Vídeos,
  Capturas de Tela, Recentemente Apagadas e Meus Álbuns (~/.config/macbook-fotos/albuns.json).
- Foto aberta: ← → navegam, . favorita, ⌘I informações, ⌘R gira. Editar: Ajustar (Luz, Cor, Preto e Branco),
  Filtros e Cortar com proporção. A edição não altera o arquivo: os parâmetros ficam guardados e a imagem é
  desenhada com eles; Arquivo ▸ Exportar grava um JPEG novo.
- Apagar Foto manda para Recentemente Apagadas (lista do app); Apagar Definitivamente manda o arquivo para a
  Lixeira pelo kioclient5. Nada é apagado de verdade.
- Arquivo ▸ Importar copia de uma pasta, câmera ou pendrive (DCIM) para ~/Imagens/Fotos/AAAA/MM, sem duplicatas.
"""
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import unicodedata
from bisect import bisect_right
from collections import OrderedDict
from contextlib import closing
from datetime import datetime

try:
    import marca                      # comum/marca.py: nomes da marca ativa (Pomar, ou o pacote instalado)
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'comum'))
    import marca
from PyQt5.QtCore import (QEvent, QMimeData, QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, QSizeF,
                          QStandardPaths, QThreadPool, QTimer, QUrl, Qt, pyqtSignal)
from PyQt5.QtGui import (QColor, QDrag, QFont, QFontMetrics, QIcon, QImage, QImageReader, QKeySequence,
                         QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF, QTransform)
from PyQt5.QtWidgets import (QAbstractScrollArea, QAction, QApplication, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                             QListWidget, QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton, QSlider,
                             QStackedWidget, QVBoxLayout, QWidget)

__version__ = '1.0.0'
AZUL = QColor(10, 132, 255)
EXT_FOTO = {'jpg', 'jpeg', 'png', 'heic', 'heif', 'webp', 'tif', 'tiff', 'bmp', 'gif', 'avif', 'jxl',
            'dng', 'cr2', 'nef', 'arw', 'orf', 'rw2'}
EXT_VIDEO = {'mp4', 'mov', 'm4v'}
EXT_MIDIA = EXT_FOTO | EXT_VIDEO
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']
MESES_CURTO = ['jan.', 'fev.', 'mar.', 'abr.', 'maio', 'jun.', 'jul.', 'ago.', 'set.', 'out.', 'nov.', 'dez.']
SEMANA = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
DIAS_APAGADAS = 30
FILTROS = [('Original', {}),
           ('Vívido', {'cor': 30, 'contraste': 12}),
           ('Vívido Quente', {'cor': 30, 'contraste': 12, 'temperatura': 30}),
           ('Vívido Frio', {'cor': 30, 'contraste': 12, 'temperatura': -30}),
           ('Dramático', {'contraste': 35, 'luz': -12, 'cor': -15}),
           ('Dramático Quente', {'contraste': 35, 'luz': -12, 'temperatura': 25}),
           ('Dramático Frio', {'contraste': 35, 'luz': -12, 'temperatura': -25}),
           ('Mono', {'pb': 100}),
           ('Prata', {'pb': 100, 'luz': 12, 'contraste': -12}),
           ('Noir', {'pb': 100, 'contraste': 55, 'luz': -12})]
PROPORCOES = [('Livre', None), ('Original', 'orig'), ('Quadrado', 1.0), ('16:9', 16 / 9), ('4:3', 4 / 3),
              ('3:2', 3 / 2), ('9:16', 9 / 16), ('3:4', 3 / 4)]
RE_CAPTURA = re.compile(r'^(captura de tela|captura|screenshot|screen shot|instant[aâ]neo|spectacle)', re.I)


# ---------------------------------------------------------------- pastas e utilidades
def _pasta(var, padrao, nome):
    base = os.environ.get(var) or os.path.expanduser(padrao)
    p = os.path.join(base, nome)
    os.makedirs(p, exist_ok=True)
    return p


def pasta_config():
    return _pasta('XDG_CONFIG_HOME', '~/.config', 'macbook-fotos')


def pasta_cache():
    return _pasta('XDG_CACHE_HOME', '~/.cache', 'macbook-fotos')


def pasta_imagens():
    return (os.environ.get('MACBOOK_FOTOS_IMAGENS') or QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
            or os.path.expanduser('~/Imagens'))


def pasta_mesa():
    return QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or os.path.expanduser('~/Mesa')


def destino_importacao():
    return os.environ.get('MACBOOK_FOTOS_DESTINO') or os.path.join(pasta_imagens(), 'Fotos')


def ler_json(arq, padrao):
    try:
        with open(arq, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def gravar_json(arq, dados):
    tmp = arq + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dados, f, indent=1, ensure_ascii=False)
    os.replace(tmp, arq)


def ext_de(caminho):
    return os.path.splitext(caminho)[1][1:].lower()


def sem_acento(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s.lower()) if unicodedata.category(c) != 'Mn')


def tamanho_legivel(n):
    for u in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1000 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'bytes' else f'{n:.1f} {u}'.replace('.', ',')
        n /= 1000


def duracao_texto(s):
    s = int(round(s or 0))
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


def data_longa(d):
    return f'{d.day} de {MESES[d.month - 1]} de {d.year}'


def data_curta(d):
    return f'{d.day} de {MESES_CURTO[d.month - 1]} de {d.year}'


def contagem(itens):
    v = sum(1 for i in itens if i.video)
    f = len(itens) - v
    partes = []
    if f:
        partes.append(f'{f} foto' + ('s' if f > 1 else ''))
    if v:
        partes.append(f'{v} vídeo' + ('s' if v > 1 else ''))
    return ', '.join(partes) or 'Nenhum item'


def nome_livre(pasta, nome):
    base, ext = os.path.splitext(nome)
    alvo, n = os.path.join(pasta, nome), 1
    while os.path.exists(alvo):
        n += 1
        alvo = os.path.join(pasta, f'{base} ({n}){ext}')
    return alvo


def tema_escuro():
    try:
        with open(os.path.expanduser('~/.config/macbook-aparencia')) as f:
            return f.read().strip() == 'escuro'
    except OSError:
        return QApplication.palette().color(QPalette.Window).lightness() < 128


def cores():
    if tema_escuro():
        return {'fundo': QColor(30, 30, 32), 'lateral': QColor(40, 40, 43), 'barra': QColor(44, 44, 47),
                'texto': QColor(240, 240, 242), 'sub': QColor(160, 160, 166), 'linha': QColor(255, 255, 255, 22),
                'sel': QColor(255, 255, 255, 30), 'vazio': QColor(58, 58, 62), 'visor': QColor(22, 22, 24),
                'campo': QColor(255, 255, 255, 26)}
    return {'fundo': QColor(255, 255, 255), 'lateral': QColor(240, 240, 243), 'barra': QColor(246, 246, 248),
            'texto': QColor(28, 28, 30), 'sub': QColor(128, 128, 134), 'linha': QColor(0, 0, 0, 22),
            'sel': QColor(0, 0, 0, 22), 'vazio': QColor(228, 228, 232), 'visor': QColor(250, 250, 252),
            'campo': QColor(0, 0, 0, 16)}


def css(c):
    return f'rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})'


# ---------------------------------------------------------------- EXIF (JPEG e TIFF, sem bibliotecas)
TAGS_EXIF = {0x010F: 'fabricante', 0x0110: 'modelo', 0x0112: 'orientacao', 0x0132: 'data_mod',
             0x9003: 'data', 0x9004: 'data_dig', 0xA002: 'largura', 0xA003: 'altura'}


def ler_exif(caminho):
    """{'data', 'fabricante', 'modelo', 'orientacao', ...} de JPEG, TIFF e RAW baseados em TIFF."""
    try:
        with open(caminho, 'rb') as f:
            d = f.read(256 * 1024)
            if d[:4] in (b'II*\x00', b'MM\x00*'):
                d += f.read(768 * 1024)
    except OSError:
        return {}
    if d[:2] == b'\xff\xd8':
        i = 2
        while i + 4 <= len(d):
            if d[i] != 0xFF:
                return {}
            marca = d[i + 1]
            if marca == 0xFF:                       # preenchimento
                i += 1
                continue
            if marca in (0xD8, 0x01) or 0xD0 <= marca <= 0xD7:
                i += 2
                continue
            if marca in (0xDA, 0xD9):               # começou a imagem: não há EXIF
                return {}
            tam = struct.unpack('>H', d[i + 2:i + 4])[0]
            if marca == 0xE1 and d[i + 4:i + 10] == b'Exif\x00\x00':
                return analisar_tiff(d[i + 10:i + 2 + tam])
            i += 2 + tam
        return {}
    if d[:4] in (b'II*\x00', b'MM\x00*'):
        return analisar_tiff(d)
    return {}


def analisar_tiff(t):
    if len(t) < 8 or t[:2] not in (b'II', b'MM'):
        return {}
    e = '<' if t[:2] == b'II' else '>'
    out, vistos = {}, set()

    def ifd(pos, prof):
        if prof > 3 or pos in vistos or pos + 2 > len(t):
            return
        vistos.add(pos)
        n = struct.unpack(e + 'H', t[pos:pos + 2])[0]
        for k in range(min(n, 512)):
            p = pos + 2 + 12 * k
            if p + 12 > len(t):
                return
            tag, tipo, cont = struct.unpack(e + 'HHI', t[p:p + 8])
            val = t[p + 8:p + 12]
            if tag == 0x8769:                       # sub-IFD do EXIF
                ifd(struct.unpack(e + 'I', val)[0], prof + 1)
                continue
            nome = TAGS_EXIF.get(tag)
            if not nome:
                continue
            if tipo == 2:
                off = struct.unpack(e + 'I', val)[0]
                raw = val[:cont] if cont <= 4 else t[off:off + cont]
                v = raw.split(b'\x00')[0].decode('utf-8', 'replace').strip()
            elif tipo == 3:
                v = struct.unpack(e + 'H', val[:2])[0]
            elif tipo == 4:
                v = struct.unpack(e + 'I', val)[0]
            else:
                continue
            if v != '':
                out.setdefault(nome, v)
    try:
        ifd(struct.unpack(e + 'I', t[4:8])[0], 0)
    except struct.error:
        pass
    return out


def data_exif(ex):
    for k in ('data', 'data_dig', 'data_mod'):
        s = ex.get(k)
        if isinstance(s, str):
            try:
                return datetime.strptime(s[:19], '%Y:%m:%d %H:%M:%S')
            except ValueError:
                pass
    return None


def camera_exif(ex):
    fab, mod = str(ex.get('fabricante', '')).strip(), str(ex.get('modelo', '')).strip()
    if not mod:
        return fab
    if fab and not mod.lower().startswith(fab.split()[0].lower()):
        return f'{fab} {mod}'
    return mod


def sondar_video(caminho):
    """Dimensões, duração e data de criação de um vídeo pelo ffprobe."""
    try:
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'stream=width,height:stream_tags=rotate:format=duration:format_tags=creation_time',
                            '-of', 'json', caminho], capture_output=True, text=True, timeout=15)
        j = json.loads(r.stdout or '{}')
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    out = {}
    st = (j.get('streams') or [{}])[0]
    w, h = int(st.get('width') or 0), int(st.get('height') or 0)
    if str((st.get('tags') or {}).get('rotate', '0')) in ('90', '270', '-90'):
        w, h = h, w
    out['largura'], out['altura'] = w, h
    fmt = j.get('format') or {}
    try:
        out['duracao'] = float(fmt.get('duration') or 0)
    except ValueError:
        out['duracao'] = 0.0
    ct = (fmt.get('tags') or {}).get('creation_time')
    if ct:
        try:
            d = datetime.fromisoformat(ct.replace('Z', '+00:00'))
            out['data'] = d.astimezone().replace(tzinfo=None) if d.tzinfo else d
            if out['data'].year < 1980:
                del out['data']
        except ValueError:
            pass
    return out


def indexar(caminho, st):
    """Uma linha do índice para o arquivo."""
    video = ext_de(caminho) in EXT_VIDEO
    data, w, h, camera, dur = None, 0, 0, '', 0.0
    if video:
        v = sondar_video(caminho)
        data, w, h, dur = v.get('data'), v.get('largura', 0), v.get('altura', 0), v.get('duracao', 0.0)
    else:
        ex = ler_exif(caminho)
        data = data_exif(ex)
        camera = camera_exif(ex)
        s = QImageReader(caminho).size()
        if s.isValid():
            w, h = s.width(), s.height()
        else:
            w, h = int(ex.get('largura') or 0), int(ex.get('altura') or 0)
        if ex.get('orientacao') in (5, 6, 7, 8):
            w, h = h, w
    if data is None:
        data = datetime.fromtimestamp(st.st_mtime)
    return {'caminho': caminho, 'mtime': st.st_mtime, 'tamanho': st.st_size,
            'data': data.strftime('%Y-%m-%d %H:%M:%S'), 'largura': w, 'altura': h, 'camera': camera,
            'video': int(video), 'duracao': dur}


def e_captura(caminho):
    if RE_CAPTURA.match(os.path.basename(caminho)):
        return True
    partes = sem_acento(os.path.dirname(caminho)).split(os.sep)[-3:]
    return any('captura' in p or 'screenshot' in p for p in partes)


# ---------------------------------------------------------------- biblioteca
class Item:
    __slots__ = ('caminho', 'mtime', 'tamanho', 'data', 'largura', 'altura', 'camera', 'video', 'duracao',
                 'adicionado', 'nome', 'chave', '_busca')

    def __init__(self, r):
        self.caminho = r['caminho']
        self.mtime, self.tamanho = r['mtime'], r['tamanho']
        self.data = datetime.fromisoformat(r['data'])
        self.largura, self.altura = r['largura'] or 0, r['altura'] or 0
        self.camera = r['camera'] or ''
        self.video, self.duracao = bool(r['video']), r['duracao'] or 0
        self.adicionado = r['adicionado'] or 0
        self.nome = os.path.basename(self.caminho)
        self.chave = hashlib.sha1(f'{self.caminho}|{self.mtime}|{self.tamanho}'.encode()).hexdigest()
        self._busca = None

    def busca(self):
        if self._busca is None:
            d = self.data
            self._busca = sem_acento(' '.join([
                self.nome, d.strftime('%d/%m/%Y'), d.strftime('%Y-%m-%d'), d.strftime('%m/%Y'), str(d.year),
                MESES[d.month - 1], MESES_CURTO[d.month - 1].rstrip('.'), SEMANA[d.weekday()], self.camera,
                'video' if self.video else 'foto']))
        return self._busca


def buscar(itens, texto):
    toks = [sem_acento(t) for t in texto.split() if t.lower() not in ('de', 'do', 'da', 'em')]
    if not toks:
        return list(itens)
    return [i for i in itens if all(t in i.busca() for t in toks)]


class Biblioteca:
    def __init__(self):
        self.dir_cfg, self.dir_cache = pasta_config(), pasta_cache()
        self.arq_db = os.path.join(self.dir_cache, 'indice.sqlite3')
        self.arq_cfg = os.path.join(self.dir_cfg, 'config.json')
        self.arq_estado = os.path.join(self.dir_cfg, 'biblioteca.json')
        self.arq_albuns = os.path.join(self.dir_cfg, 'albuns.json')
        self.cfg = ler_json(self.arq_cfg, {})
        est = ler_json(self.arq_estado, {})
        self.favoritas = set(est.get('favoritas', []))
        self.apagadas = dict(est.get('apagadas', {}))       # caminho → quando foi apagada
        self.edicoes = dict(est.get('edicoes', {}))         # caminho → parâmetros (não destrutivo)
        self.albuns = ler_json(self.arq_albuns, [])
        self.itens, self.por_caminho = [], {}
        with closing(self._con()) as c:
            c.execute('CREATE TABLE IF NOT EXISTS fotos (caminho TEXT PRIMARY KEY, mtime REAL, tamanho INTEGER, '
                      'data TEXT, largura INTEGER, altura INTEGER, camera TEXT, video INTEGER, duracao REAL, '
                      'adicionado REAL)')
            c.execute('CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)')
            c.commit()

    def _con(self):
        c = sqlite3.connect(self.arq_db, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ---------- pastas e varredura
    def pastas(self):
        env = os.environ.get('MACBOOK_FOTOS_PASTAS')
        if env:
            return [p for p in env.split(os.pathsep) if p]
        return [os.path.expanduser(p) for p in (self.cfg.get('pastas') or [pasta_imagens()])]

    def listar(self):
        achados = {}
        for raiz in self.pastas():
            for dirpath, dirs, files in os.walk(raiz):
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                for f in files:
                    if f.startswith('.') or ext_de(f) not in EXT_MIDIA:
                        continue
                    c = os.path.join(dirpath, f)
                    try:
                        achados[c] = os.stat(c)
                    except OSError:
                        pass
        if self.cfg.get('incluir_mesa') and not os.environ.get('MACBOOK_FOTOS_PASTAS'):
            try:                                    # da Mesa, só as capturas de tela, sem subpastas
                for e in os.scandir(pasta_mesa()):
                    if e.is_file() and ext_de(e.name) in EXT_FOTO and RE_CAPTURA.match(e.name):
                        achados[e.path] = e.stat()
            except OSError:
                pass
        return achados

    def varrer(self, progresso=None, cancelado=None):
        """Atualiza o índice: só lê os arquivos novos ou mudados (mtime e tamanho). Devolve (mudados, removidos)."""
        arqs = self.listar()
        con = self._con()
        try:
            conhecidos = {r[0]: (r[1], r[2]) for r in con.execute('SELECT caminho, mtime, tamanho FROM fotos')}
            primeira = con.execute("SELECT valor FROM meta WHERE chave='varrido'").fetchone() is None
            agora = time.time()
            removidos = [c for c in conhecidos if c not in arqs]
            con.executemany('DELETE FROM fotos WHERE caminho=?', [(c,) for c in removidos])
            mudados = [c for c, st in arqs.items() if conhecidos.get(c) != (st.st_mtime, st.st_size)]
            mudados.sort(key=lambda c: -arqs[c].st_mtime)       # os mais recentes primeiro
            feitos = 0
            for k, c in enumerate(mudados):
                if cancelado and cancelado():
                    break
                try:
                    row = indexar(c, arqs[c])
                except Exception:
                    continue
                row['adicionado'] = 0 if primeira else agora
                con.execute('INSERT INTO fotos VALUES (:caminho, :mtime, :tamanho, :data, :largura, :altura, '
                            ':camera, :video, :duracao, :adicionado) ON CONFLICT(caminho) DO UPDATE SET '
                            'mtime=excluded.mtime, tamanho=excluded.tamanho, data=excluded.data, '
                            'largura=excluded.largura, altura=excluded.altura, camera=excluded.camera, '
                            'video=excluded.video, duracao=excluded.duracao', row)
                feitos += 1
                if k % 100 == 99:
                    con.commit()
                    if progresso:
                        progresso(k + 1, len(mudados))
            con.execute("INSERT OR REPLACE INTO meta VALUES ('varrido', '1')")
            con.commit()
        finally:
            con.close()
        return feitos, len(removidos)

    def carregar(self):
        with closing(self._con()) as c:
            rows = c.execute('SELECT * FROM fotos').fetchall()
        itens = []
        for r in rows:
            try:
                itens.append(Item(r))
            except (ValueError, TypeError):
                pass
        itens.sort(key=lambda i: (i.data, i.nome))
        self.itens = itens
        self.por_caminho = {i.caminho: i for i in itens}
        return itens

    def esquecer(self, caminho):
        with closing(self._con()) as c:
            c.execute('DELETE FROM fotos WHERE caminho=?', (caminho,))
            c.commit()
        self.favoritas.discard(caminho)
        self.apagadas.pop(caminho, None)
        self.edicoes.pop(caminho, None)
        for a in self.albuns:
            if caminho in a['fotos']:
                a['fotos'].remove(caminho)
        i = self.por_caminho.pop(caminho, None)
        if i in self.itens:
            self.itens.remove(i)
        self.gravar_estado()
        self.gravar_albuns()

    # ---------- estado
    def gravar_estado(self):
        gravar_json(self.arq_estado, {'favoritas': sorted(self.favoritas), 'apagadas': self.apagadas,
                                      'edicoes': self.edicoes})

    def gravar_albuns(self):
        gravar_json(self.arq_albuns, self.albuns)

    def gravar_cfg(self):
        gravar_json(self.arq_cfg, self.cfg)

    # ---------- seções
    def visiveis(self):
        return [i for i in self.itens if i.caminho not in self.apagadas]

    def album(self, ident):
        return next((a for a in self.albuns if a['id'] == ident), None)

    def secao(self, chave):
        vis = self.visiveis()
        if chave == 'favoritas':
            return [i for i in vis if i.caminho in self.favoritas]
        if chave == 'videos':
            return [i for i in vis if i.video]
        if chave == 'capturas':
            return [i for i in vis if e_captura(i.caminho)]
        if chave == 'importacoes':
            return sorted((i for i in vis if i.adicionado), key=lambda i: (i.adicionado, i.data))
        if chave == 'apagadas':
            return [self.por_caminho[c] for c in sorted(self.apagadas, key=self.apagadas.get) if c in self.por_caminho]
        if chave.startswith('album:'):
            a = self.album(chave[6:])
            return [self.por_caminho[c] for c in a['fotos'] if c in self.por_caminho
                    and c not in self.apagadas] if a else []
        return vis

    def memorias(self, hoje=None):
        """Cartões de memórias: Neste Dia (anos anteriores) e os meses com mais fotos."""
        hoje = hoje or datetime.now()
        vis = self.visiveis()
        cartoes, por_ano, meses = [], {}, {}
        for i in vis:
            meses.setdefault((i.data.year, i.data.month), []).append(i)
            if i.data.year < hoje.year:
                try:
                    dif = abs((i.data.replace(year=hoje.year) - hoje).days)
                except ValueError:               # 29 de fevereiro
                    continue
                if dif <= 3:
                    por_ano.setdefault(i.data.year, []).append(i)
        for ano in sorted(por_ano, reverse=True):
            cartoes.append(('Neste Dia', str(ano), por_ano[ano]))
        n = 0
        for (a, m), l in sorted(meses.items(), reverse=True):
            if len(l) >= 8 and (a, m) != (hoje.year, hoje.month):
                cartoes.append((f'{MESES[m - 1].capitalize()} de {a}', contagem(l), l))
                n += 1
                if n >= 12:
                    break
        return cartoes

    # ---------- álbuns
    def criar_album(self, nome, caminhos=()):
        ident = f'a{int(time.time() * 1000)}'
        while self.album(ident):
            ident += 'x'
        self.albuns.append({'id': ident, 'nome': nome, 'fotos': list(dict.fromkeys(caminhos))})
        self.gravar_albuns()
        return ident

    def renomear_album(self, ident, nome):
        a = self.album(ident)
        if a and nome.strip():
            a['nome'] = nome.strip()
            self.gravar_albuns()

    def apagar_album(self, ident):
        self.albuns = [a for a in self.albuns if a['id'] != ident]
        self.gravar_albuns()

    def adicionar_ao_album(self, ident, caminhos):
        a = self.album(ident)
        if not a:
            return 0
        novos = [c for c in caminhos if c not in a['fotos']]
        a['fotos'].extend(novos)
        self.gravar_albuns()
        return len(novos)

    def remover_do_album(self, ident, caminhos):
        a = self.album(ident)
        if a:
            a['fotos'] = [c for c in a['fotos'] if c not in set(caminhos)]
            self.gravar_albuns()


# ---------------------------------------------------------------- importação
def origens_camera():
    """Câmeras e pendrives montados com pasta DCIM: [(nome, caminho)]."""
    env = os.environ.get('MACBOOK_FOTOS_MIDIA')
    usuario = os.environ.get('USER') or os.path.basename(os.path.expanduser('~'))
    bases = [env] if env else [f'/media/{usuario}', f'/run/media/{usuario}']
    out = []
    for b in bases:
        try:
            for e in sorted(os.scandir(b), key=lambda e: e.name):
                d = os.path.join(e.path, 'DCIM')
                if e.is_dir() and os.path.isdir(d):
                    out.append((e.name, d))
        except OSError:
            pass
    return out


def hash_arquivo(c):
    h = hashlib.sha1()
    with open(c, 'rb') as f:
        for bloco in iter(lambda: f.read(1 << 20), b''):
            h.update(bloco)
    return h.hexdigest()


def importar(origem, destino, existentes, progresso=None):
    """Copia fotos e vídeos de `origem` para destino/AAAA/MM, pulando duplicatas (mesmo tamanho e mesmo hash).
    Devolve (copiados, pulados). `progresso(feito, total)` pode devolver False para parar."""
    por_tam = {}
    for c in existentes:
        try:
            por_tam.setdefault(os.path.getsize(c), []).append(c)
        except OSError:
            pass
    hashes = {}

    def h(c):
        if c not in hashes:
            hashes[c] = hash_arquivo(c)
        return hashes[c]
    arqs = []
    for dirpath, dirs, files in os.walk(origem):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        arqs += [os.path.join(dirpath, f) for f in sorted(files) if not f.startswith('.') and ext_de(f) in EXT_MIDIA]
    copiados, pulados = [], 0
    for k, c in enumerate(arqs):
        if progresso and progresso(k, len(arqs)) is False:
            break
        try:
            st = os.stat(c)
            if any(h(x) == h(c) for x in por_tam.get(st.st_size, [])):
                pulados += 1
                continue
            if ext_de(c) in EXT_VIDEO:
                data = sondar_video(c).get('data')
            else:
                data = data_exif(ler_exif(c))
            data = data or datetime.fromtimestamp(st.st_mtime)
            pasta = os.path.join(destino, f'{data.year:04d}', f'{data.month:02d}')
            os.makedirs(pasta, exist_ok=True)
            alvo = nome_livre(pasta, os.path.basename(c))
            shutil.copy2(c, alvo)
        except OSError:
            continue
        copiados.append(alvo)
        por_tam.setdefault(st.st_size, []).append(alvo)
        hashes[alvo] = h(c)
    if progresso:
        progresso(len(arqs), len(arqs))
    return copiados, pulados


# ---------------------------------------------------------------- imagens e edição não destrutiva
def ler_imagem(caminho, max_lado=None):
    r = QImageReader(caminho)
    r.setAutoTransform(True)
    if max_lado:
        s = r.size()
        if s.isValid() and max(s.width(), s.height()) > max_lado:
            r.setScaledSize(s.scaled(max_lado, max_lado, Qt.KeepAspectRatio))
    img = r.read()
    if img.isNull():
        return img
    if img.hasAlphaChannel():                       # fundo branco, como o Fotos mostra PNGs transparentes
        out = QImage(img.size(), QImage.Format_RGB32)
        out.fill(Qt.white)
        p = QPainter(out)
        p.drawImage(0, 0, img)
        p.end()
        return out
    return img.convertToFormat(QImage.Format_RGB32)


def quadro_video(caminho, tam=256, duracao=0.0):
    t = min(1.0, duracao / 2) if duracao else 0
    filtro = f"scale='if(gt(iw,ih),-2,{tam})':'if(gt(iw,ih),{tam},-2)'"
    try:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.2f}', '-i', caminho, '-frames:v', '1', '-vf', filtro,
                            '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return QImage()
    img = QImage.fromData(r.stdout, 'JPG')
    return img.convertToFormat(QImage.Format_RGB32) if not img.isNull() else img


def caminho_miniatura(item, tam):
    return os.path.join(pasta_cache(), 'miniaturas', item.chave[:2], f'{item.chave}_{tam}.jpg')


def gerar_miniatura(item, tam=256):
    """Miniatura com o lado menor = tam (cache em disco). Roda nas threads do carregador."""
    dest = caminho_miniatura(item, tam)
    if os.path.exists(dest):
        img = QImage(dest)
        if not img.isNull():
            return img
    if item.video:
        img = quadro_video(item.caminho, tam, item.duracao)
    else:
        r = QImageReader(item.caminho)
        r.setAutoTransform(True)
        s = r.size()
        if s.isValid():
            alvo = s.scaled(tam, tam, Qt.KeepAspectRatioByExpanding)
            if max(alvo.width(), alvo.height()) > tam * 4:          # panoramas
                alvo = s.scaled(tam * 4, tam * 4, Qt.KeepAspectRatio)
            if alvo.width() < s.width():
                r.setScaledSize(alvo)
        img = r.read()
        if not img.isNull() and img.hasAlphaChannel():
            out = QImage(img.size(), QImage.Format_RGB32)
            out.fill(Qt.white)
            p = QPainter(out)
            p.drawImage(0, 0, img)
            p.end()
            img = out
    if img.isNull():
        return img
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f'{dest}.{os.getpid()}-{threading.get_ident()}.tmp'      # duas threads podem gerar a mesma
    try:
        if img.save(tmp, 'JPG', 85):
            os.replace(tmp, dest)
    except OSError:
        pass
    return img


def edicao_vazia(ed):
    return not ed or not any(ed.get(k) for k in ('girar', 'corte', 'luz', 'cor', 'pb', 'filtro'))


def parametros(ed):
    p = dict(dict(FILTROS).get((ed or {}).get('filtro') or 'Original', {}))
    for k in ('luz', 'cor', 'pb'):
        p[k] = p.get(k, 0) + (ed or {}).get(k, 0)
    return p


def ajustar(img, luz=0, cor=0, pb=0, contraste=0, temperatura=0):
    """Luz, Cor e Preto e Branco (de -100 a 100; P&B de 0 a 100) com numpy. Devolve uma QImage nova."""
    if not any((luz, cor, pb, contraste, temperatura)) or img.isNull():
        return img
    try:
        import numpy as np
    except ImportError:
        return img
    src = img.convertToFormat(QImage.Format_RGB32)
    w, h, bpl = src.width(), src.height(), src.bytesPerLine()
    ptr = src.constBits()
    ptr.setsize(h * bpl)
    a = np.frombuffer(ptr, np.uint8).reshape(h, bpl)[:, :w * 4].reshape(h, w, 4)
    v = a[..., :3].astype(np.float32) * (1 / 255)          # BGR
    if luz > 0:                                             # clareia meios-tons sem estourar as altas luzes
        v = 1 - (1 - np.clip(v, 0, 1)) ** (1 + luz / 60)
    elif luz < 0:
        v = np.clip(v, 0, 1) ** (1 - luz / 60)
    if contraste:
        v = (v - 0.5) * (1 + contraste / 100) + 0.5
    if temperatura:
        t = temperatura / 100 * 0.10
        v[..., 2] += t
        v[..., 0] -= t
    lum = v[..., 0:1] * 0.114 + v[..., 1:2] * 0.587 + v[..., 2:3] * 0.299
    if cor:
        v = lum + (v - lum) * (1 + cor / 100)
    if pb:
        f = min(1.0, pb / 100)
        v = v * (1 - f) + lum * f
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = np.clip(v * 255 + 0.5, 0, 255)
    out[..., 3] = 255
    return QImage(out.data, w, h, 4 * w, QImage.Format_RGB32).copy()


def girar_edicao(ed, graus=90):
    """Gira a edição (e o corte, que fica no referencial já girado)."""
    ed = dict(ed or {})
    g = graus % 360
    ed['girar'] = (ed.get('girar', 0) + g) % 360
    c = ed.get('corte')
    if c:
        x, y, w, h = c
        for _ in range(g // 90):                   # 90° horário: (x, y) → (1 − y − h, x)
            x, y, w, h = 1 - y - h, x, h, w
        ed['corte'] = [round(x, 5), round(y, 5), round(w, 5), round(h, 5)]
    if not ed['girar']:
        ed.pop('girar')
    return ed


def renderizar(img, ed, sem_corte=False):
    """Aplica a edição guardada: girar → cortar → filtro e ajustes."""
    if edicao_vazia(ed) or img.isNull():
        return img
    g = ed.get('girar', 0) % 360
    if g:
        img = img.transformed(QTransform().rotate(g))
    c = ed.get('corte')
    if c and not sem_corte:
        x, y, w, h = c
        W, H = img.width(), img.height()
        r = QRect(round(x * W), round(y * H), max(1, round(w * W)), max(1, round(h * H))).intersected(img.rect())
        if r.width() > 0 and r.height() > 0:
            img = img.copy(r)
    return ajustar(img, **parametros(ed))


def exportar_jpeg(item, ed, destino, qualidade=92):
    img = ler_imagem(item.caminho)
    if img.isNull():
        return False
    img = renderizar(img, ed).convertToFormat(QImage.Format_RGB32)
    return img.save(destino, 'JPG', qualidade)


# ---------------------------------------------------------------- carregador de miniaturas
class _Sinais(QObject):
    pronto = pyqtSignal(str, QImage)


class _Tarefa(QRunnable):
    def __init__(self, chave, item, tam_disco, tam, ed, sinais):
        super().__init__()
        self.setAutoDelete(True)
        self.args = (chave, item, tam_disco, tam, ed)
        self.sinais = sinais

    def run(self):
        chave, item, tam_disco, tam, ed = self.args
        try:
            img = gerar_miniatura(item, tam_disco)
            if not img.isNull():
                if ed:
                    img = renderizar(img, ed)
                s = img.size()
                if min(s.width(), s.height()) > tam:
                    img = img.scaled(s.scaled(tam, tam, Qt.KeepAspectRatioByExpanding), Qt.IgnoreAspectRatio,
                                     Qt.SmoothTransformation)
        except Exception:
            img = QImage()
        try:
            self.sinais.pronto.emit(chave, img)
        except RuntimeError:
            pass


class Carregador(QObject):
    """Miniaturas sob demanda: só as pedidas (visíveis), em threads, com cache LRU limitado em bytes."""
    atualizado = pyqtSignal()

    def __init__(self, bib, limite_mb=128):
        super().__init__()
        self.bib = bib
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(max(1, min(3, (os.cpu_count() or 2) // 2)))
        self.cache = OrderedDict()
        self.bytes, self.limite = 0, limite_mb * 2 ** 20
        self.pendentes = set()
        self.sinais = _Sinais()
        self.sinais.pronto.connect(self._pronto)
        self._lote = QTimer(self)
        self._lote.setSingleShot(True)
        self._lote.setInterval(40)
        self._lote.timeout.connect(self.atualizado.emit)

    def chave(self, item, tam):
        ed = self.bib.edicoes.get(item.caminho)
        return f'{item.chave}|{tam}|{json.dumps(ed, sort_keys=True) if ed else ""}'

    def obter(self, item, tam):
        tam_mem = 128 if tam <= 128 else 256 if tam <= 256 else 640
        k = self.chave(item, tam_mem)
        px = self.cache.get(k)
        if px is not None:
            self.cache.move_to_end(k)
            return px
        if k not in self.pendentes:
            self.pendentes.add(k)
            ed = self.bib.edicoes.get(item.caminho)
            self.pool.start(_Tarefa(k, item, 256 if tam_mem <= 256 else 640, tam_mem, ed, self.sinais))
        return None

    def _pronto(self, k, img):
        self.pendentes.discard(k)
        px = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        old = self.cache.pop(k, None)
        if old is not None:
            self.bytes -= old.width() * old.height() * 4
        self.cache[k] = px
        self.bytes += px.width() * px.height() * 4
        while self.bytes > self.limite and len(self.cache) > 1:
            _, v = self.cache.popitem(last=False)
            self.bytes -= v.width() * v.height() * 4
        if not self._lote.isActive():
            self._lote.start()

    def cancelar(self):
        """Tira da fila o que ainda não começou (rolagem rápida)."""
        self.pool.clear()
        self.pendentes.clear()

    def esperar(self, ms=10000):
        self.pool.waitForDone(ms)


# ---------------------------------------------------------------- símbolos (estilo SF Symbols)
def _coracao():
    cam = QPainterPath()
    cam.moveTo(12, 20.5)
    cam.cubicTo(1.5, 13.5, 2, 4.5, 7.5, 4.5)
    cam.cubicTo(10, 4.5, 11.5, 6.5, 12, 8)
    cam.cubicTo(12.5, 6.5, 14, 4.5, 16.5, 4.5)
    cam.cubicTo(22, 4.5, 22.5, 13.5, 12, 20.5)
    return cam


def simbolo(nome, cor, tam=18):
    px = QPixmap(tam, tam)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(tam / 24, tam / 24)
    p.setPen(QPen(cor, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)

    def montanha(r):
        cam = QPainterPath()
        cam.moveTo(r.left() + 1, r.bottom() - 1)
        cam.lineTo(r.left() + r.width() * 0.38, r.top() + r.height() * 0.45)
        cam.lineTo(r.left() + r.width() * 0.62, r.top() + r.height() * 0.72)
        cam.lineTo(r.left() + r.width() * 0.75, r.top() + r.height() * 0.58)
        cam.lineTo(r.right() - 1, r.bottom() - 1)
        p.drawPath(cam)
    if nome == 'biblioteca':
        p.drawLine(QPointF(7, 4), QPointF(19, 4))
        p.drawLine(QPointF(19, 4), QPointF(21, 6))
        r = QRectF(3, 7, 16, 13)
        p.drawRoundedRect(r, 2.5, 2.5)
        montanha(r)
    elif nome == 'foto':
        r = QRectF(3, 5, 18, 14)
        p.drawRoundedRect(r, 2.5, 2.5)
        montanha(r)
        p.drawEllipse(QPointF(15.5, 9.5), 1.4, 1.4)
    elif nome == 'memorias':
        p.drawArc(QRectF(3, 3, 18, 18), 100 * 16, 300 * 16)
        p.drawLine(QPointF(12, 3), QPointF(9.5, 1.5))
        p.setPen(Qt.NoPen)
        p.setBrush(cor)
        p.drawPolygon(QPolygonF([QPointF(10, 8), QPointF(16, 12), QPointF(10, 16)]))
    elif nome in ('coracao', 'coracao-cheio'):
        if nome == 'coracao-cheio':
            p.setBrush(cor)
        p.drawPath(_coracao())
    elif nome == 'importar':
        p.drawPolyline(QPolygonF([QPointF(4, 13), QPointF(4, 19.5), QPointF(20, 19.5), QPointF(20, 13)]))
        p.drawLine(QPointF(12, 3.5), QPointF(12, 14.5))
        p.drawPolyline(QPolygonF([QPointF(8, 10.5), QPointF(12, 14.5), QPointF(16, 10.5)]))
    elif nome == 'video':
        p.drawRoundedRect(QRectF(2.5, 6.5, 13.5, 11), 2.5, 2.5)
        p.drawPolygon(QPolygonF([QPointF(16, 10.5), QPointF(21.5, 7.5), QPointF(21.5, 16.5), QPointF(16, 13.5)]))
    elif nome == 'captura':
        for a, b, c in (((3, 8), (3, 4), (7, 4)), ((17, 4), (21, 4), (21, 8)), ((21, 16), (21, 20), (17, 20)),
                        ((7, 20), (3, 20), (3, 16))):
            p.drawPolyline(QPolygonF([QPointF(*a), QPointF(*b), QPointF(*c)]))
        p.drawRoundedRect(QRectF(7.5, 8.5, 9, 7), 1.5, 1.5)
    elif nome == 'lixo':
        p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
        p.drawPolyline(QPolygonF([QPointF(9, 6.5), QPointF(9.5, 3.5), QPointF(14.5, 3.5), QPointF(15, 6.5)]))
        p.drawPolyline(QPolygonF([QPointF(6, 6.5), QPointF(7, 20.5), QPointF(17, 20.5), QPointF(18, 6.5)]))
        p.drawLine(QPointF(10, 10), QPointF(10.3, 17))
        p.drawLine(QPointF(14, 10), QPointF(13.7, 17))
    elif nome == 'album':
        p.drawRoundedRect(QRectF(3, 9, 18, 12), 2, 2)
        p.drawLine(QPointF(5, 6), QPointF(19, 6))
        p.drawLine(QPointF(7.5, 3), QPointF(16.5, 3))
    elif nome in ('voltar', 'avancar'):
        if nome == 'avancar':
            p.translate(24, 0)
            p.scale(-1, 1)
        p.setPen(QPen(cor, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(15, 4), QPointF(8, 12), QPointF(15, 20)]))
    elif nome == 'info':
        p.drawEllipse(QRectF(3, 3, 18, 18))
        p.drawLine(QPointF(12, 11), QPointF(12, 17))
        p.setBrush(cor)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(12, 7.5), 1.3, 1.3)
    elif nome == 'girar':
        p.translate(24, 0)
        p.scale(-1, 1)
        p.drawRoundedRect(QRectF(8, 10, 12, 10), 1.5, 1.5)
        cam = QPainterPath()
        cam.moveTo(5, 13)
        cam.cubicTo(5, 7, 9, 4, 14, 5)
        p.drawPath(cam)
        p.drawLine(QPointF(5, 13), QPointF(2.5, 10.5))
        p.drawLine(QPointF(5, 13), QPointF(7.5, 10.5))
    elif nome == 'recuperar':
        cam = QPainterPath()
        cam.moveTo(6, 9)
        cam.arcTo(QRectF(5, 5, 15, 15), 150, -300)
        p.drawPath(cam)
        p.drawPolyline(QPolygonF([QPointF(5, 4.5), QPointF(6, 9), QPointF(10.5, 8.5)]))
    elif nome in ('mais', 'menos'):
        p.drawLine(QPointF(6, 12), QPointF(18, 12))
        if nome == 'mais':
            p.drawLine(QPointF(12, 6), QPointF(12, 18))
    elif nome == 'lateral':
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 2.5, 2.5)
        p.drawLine(QPointF(9, 5), QPointF(9, 19))
    elif nome == 'buscar':
        p.drawEllipse(QRectF(4, 4, 12, 12))
        p.drawLine(QPointF(14.5, 14.5), QPointF(20, 20))
    elif nome == 'play':
        p.setPen(Qt.NoPen)
        p.setBrush(cor)
        p.drawPolygon(QPolygonF([QPointF(7, 4), QPointF(20, 12), QPointF(7, 20)]))
    elif nome == 'editar':
        for y, x in ((6, 15), (12, 8), (18, 13)):
            p.drawLine(QPointF(3, y), QPointF(21, y))
            p.setBrush(cor)
            p.drawEllipse(QPointF(x, y), 2.2, 2.2)
            p.setBrush(Qt.NoBrush)
    elif nome == 'sol':
        p.drawEllipse(QPointF(12, 12), 4, 4)
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(12 + 7 * math.cos(a), 12 + 7 * math.sin(a)),
                       QPointF(12 + 9.5 * math.cos(a), 12 + 9.5 * math.sin(a)))
    elif nome in ('cor', 'pb'):
        p.drawEllipse(QRectF(3, 3, 18, 18))
        p.setPen(Qt.NoPen)
        p.setBrush(cor)
        cam = QPainterPath()
        cam.moveTo(12, 3)
        cam.arcTo(QRectF(3, 3, 18, 18), 90, 180 if nome == 'pb' else 120)
        cam.closeSubpath() if nome == 'pb' else cam.lineTo(12, 12)
        p.drawPath(cam)
    elif nome == 'cortar':
        p.drawLine(QPointF(7, 3), QPointF(7, 17))
        p.drawLine(QPointF(7, 17), QPointF(21, 17))
        p.drawLine(QPointF(3, 7), QPointF(17, 7))
        p.drawLine(QPointF(17, 7), QPointF(17, 21))
    p.end()
    return px


# ---------------------------------------------------------------- controles pintados à mão
class Faixa(QWidget):
    """Barra de ferramentas pintada à mão: o Kvantum ignora o fundo vindo de folha de estilo."""

    def paintEvent(self, e):
        p = QPainter(self)
        c = cores()
        p.fillRect(self.rect(), c['barra'])
        p.setPen(QColor(0, 0, 0, 110) if tema_escuro() else QColor(0, 0, 0, 40))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


class Fundo(QWidget):
    def __init__(self, chave='fundo'):
        super().__init__()
        self.chave = chave

    def paintEvent(self, e):
        QPainter(self).fillRect(self.rect(), cores()[self.chave])


class Botao(QWidget):
    clicado = pyqtSignal()

    def __init__(self, nome, dica=''):
        super().__init__()
        self.nome, self.marcado, self.cor = nome, False, None
        self.setFixedSize(34, 30)
        self.setToolTip(dica)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        if self.marcado:
            cam = QPainterPath()
            cam.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)
            p.fillPath(cam, cores()['sel'])
        cor = self.cor or (QColor(235, 235, 240) if tema_escuro() else QColor(60, 60, 66))
        p.drawPixmap(8, 6, simbolo(self.nome, cor, 18))

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.pos()) and self.isEnabled():
            self.clicado.emit()


class BotaoTexto(QWidget):
    clicado = pyqtSignal()

    def __init__(self, texto, primario=False):
        super().__init__()
        self.texto, self.primario = texto, primario
        self.setCursor(Qt.PointingHandCursor)
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold if primario else QFont.Normal)
        self.setFont(f)
        self.setFixedHeight(28)
        self.setFixedWidth(QFontMetrics(f).horizontalAdvance(texto) + 28)

    def definir(self, texto):
        self.texto = texto
        self.setFixedWidth(QFontMetrics(self.font()).horizontalAdvance(texto) + 28)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        if not self.isEnabled():
            p.setOpacity(0.4)
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        p.fillPath(cam, AZUL if self.primario else c['campo'])
        p.setPen(Qt.white if self.primario else c['texto'])
        p.drawText(self.rect(), Qt.AlignCenter, self.texto)

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.pos()) and self.isEnabled():
            self.clicado.emit()


class Segmentos(QWidget):
    """Controle segmentado do macOS (Anos | Meses | Dias | Todas as Fotos)."""
    mudou = pyqtSignal(int)

    def __init__(self, opcoes):
        super().__init__()
        self.opcoes, self.atual = opcoes, 0
        f = QFont(self.font())
        f.setPixelSize(12)
        self.setFont(f)
        fm = QFontMetrics(f)
        self.larg = [fm.horizontalAdvance(o) + 26 for o in opcoes]
        self.setFixedSize(sum(self.larg) + 4, 28)
        self.setCursor(Qt.PointingHandCursor)

    def definir(self, i):
        self.atual = i
        self.update()

    def _rects(self):
        x = 2
        for w in self.larg:
            yield QRectF(x, 2, w, self.height() - 4)
            x += w

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        escuro = tema_escuro()
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.fillPath(cam, c['campo'])
        for i, (r, o) in enumerate(zip(self._rects(), self.opcoes)):
            if i == self.atual:
                cam = QPainterPath()
                cam.addRoundedRect(r, 6, 6)
                p.fillPath(cam, QColor(99, 99, 104) if escuro else QColor(255, 255, 255))
                if not escuro:
                    p.setPen(QColor(0, 0, 0, 30))
                    p.drawPath(cam)
            p.setPen(c['texto'])
            f = QFont(self.font())
            f.setWeight(QFont.DemiBold if i == self.atual else QFont.Normal)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, o)

    def mousePressEvent(self, e):
        for i, r in enumerate(self._rects()):
            if r.contains(QPointF(e.pos())) and i != self.atual:
                self.atual = i
                self.update()
                self.mudou.emit(i)
                return


# ---------------------------------------------------------------- barra lateral
class Lateral(QWidget):
    escolhido = pyqtSignal(str)
    menu = pyqtSignal(str, QPoint)
    renomear = pyqtSignal(str)
    soltar = pyqtSignal(str, list)
    novo_album = pyqtSignal()
    MIME = 'application/x-macbook-fotos'

    def __init__(self):
        super().__init__()
        self.itens, self.atual, self.desloc, self.status, self.alvo = [], 'biblioteca', 0, '', None
        self.setFixedWidth(214)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)

    def definir(self, albuns):
        self.itens = [('cab', '', 'Fotos', ''),
                      ('item', 'biblioteca', 'Biblioteca', 'biblioteca'),
                      ('item', 'memorias', 'Memórias', 'memorias'),
                      ('item', 'favoritas', 'Favoritas', 'coracao'),
                      ('item', 'importacoes', 'Importações', 'importar'),
                      ('cab', '', 'Tipos de Mídia', ''),
                      ('item', 'videos', 'Vídeos', 'video'),
                      ('item', 'capturas', 'Capturas de Tela', 'captura'),
                      ('cab', '', 'Utilitários', ''),
                      ('item', 'apagadas', 'Recentemente Apagadas', 'lixo'),
                      ('cab', '+', 'Meus Álbuns', '')]
        self.itens += [('item', 'album:' + a['id'], a['nome'], 'album') for a in albuns]
        self.update()

    def _rects(self):
        y = 12 - self.desloc
        for it in self.itens:
            h = 30 if it[0] == 'cab' else 28
            if it[0] == 'cab' and y > 12 - self.desloc:
                y += 8
            yield it, QRect(10, y, self.width() - 20, h)
            y += h

    def _mais(self, r):
        return QRect(r.right() - 22, r.top() + 5, 20, 20)

    def item_em(self, pos):
        for it, r in self._rects():
            if r.contains(pos):
                return it, r
        return None, None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        p.fillRect(self.rect(), c['lateral'])
        p.setPen(c['linha'])
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        f = QFont(self.font())
        for it, r in self._rects():
            tipo, chave, texto, sim = it
            if tipo == 'cab':
                f.setPixelSize(11)
                f.setWeight(QFont.DemiBold)
                p.setFont(f)
                p.setPen(c['sub'])
                p.drawText(r.adjusted(6, 8, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, texto)
                if chave == '+':
                    p.drawPixmap(self._mais(r).adjusted(2, 4, 0, 0).topLeft(), simbolo('mais', c['sub'], 16))
                continue
            if chave == self.atual or chave == self.alvo:
                cam = QPainterPath()
                cam.addRoundedRect(QRectF(r), 6, 6)
                p.fillPath(cam, AZUL if chave == self.alvo else c['sel'])
            p.drawPixmap(r.left() + 6, r.top() + 5, simbolo(sim, Qt.white if chave == self.alvo else AZUL, 18))
            f.setPixelSize(13)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(Qt.white if chave == self.alvo else c['texto'])
            p.drawText(r.adjusted(32, 0, -4, 0), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(texto, Qt.ElideRight, r.width() - 36))
        if self.status:
            f.setPixelSize(11)
            p.setFont(f)
            p.fillRect(QRect(0, self.height() - 30, self.width() - 1, 30), c['lateral'])
            p.setPen(c['sub'])
            p.drawText(QRect(16, self.height() - 30, self.width() - 24, 30), Qt.AlignLeft | Qt.AlignVCenter,
                       self.status)

    def mousePressEvent(self, e):
        it, r = self.item_em(e.pos())
        if not it:
            return
        if it[0] == 'cab':
            if it[1] == '+' and self._mais(r).contains(e.pos()) and e.button() == Qt.LeftButton:
                self.novo_album.emit()
            return
        if e.button() == Qt.RightButton:
            self.menu.emit(it[1], e.globalPos())
            return
        self.escolhido.emit(it[1])

    def mouseDoubleClickEvent(self, e):
        it, _ = self.item_em(e.pos())
        if it and it[1].startswith('album:'):
            self.renomear.emit(it[1])

    def wheelEvent(self, e):
        total = sum(38 if it[0] == 'cab' else 28 for it in self.itens) + 60
        self.desloc = max(0, min(max(0, total - self.height()), self.desloc - e.angleDelta().y() // 2))
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(self.MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        it, _ = self.item_em(e.pos())
        alvo = it[1] if it and it[1].startswith('album:') else None
        if alvo != self.alvo:
            self.alvo = alvo
            self.update()
        e.setAccepted(alvo is not None)

    def dragLeaveEvent(self, e):
        self.alvo = None
        self.update()

    def dropEvent(self, e):
        alvo, self.alvo = self.alvo, None
        self.update()
        if alvo:
            caminhos = json.loads(bytes(e.mimeData().data(self.MIME)).decode())
            self.soltar.emit(alvo, caminhos)
            e.acceptProposedAction()


# ---------------------------------------------------------------- grade de miniaturas
class Grade(QAbstractScrollArea):
    """Grade desenhada à mão: só as células visíveis são pintadas e só elas pedem miniatura."""
    abrir = pyqtSignal(int)
    cartao = pyqtSignal(object)
    menu = pyqtSignal(QPoint)
    mudou_selecao = pyqtSignal()
    GAP = 2

    def __init__(self, carregador, bib):
        super().__init__()
        self.car, self.bib = carregador, bib
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalScrollBar().setSingleStep(48)
        self.modo, self.secoes, self.lista, self.cartoes = 'fotos', [], [], []
        self.tam, self.tam_cartao = 150, 300
        self.sel, self.atual, self.ancora = set(), -1, -1
        self.flutuante, self.vazio, self.dias_restantes = False, ('', ''), None
        self.blocos, self.inis, self.altura, self.cols, self.cel = [], [], 0, 1, 100.0
        self._press, self._press_idx = None, -1
        carregador.atualizado.connect(self.viewport().update)

    # ---------- conteúdo
    def set_fotos(self, secoes, flutuante=False, ao_fim=True, vazio=('', '')):
        self.modo = 'fotos'
        self.secoes = [s for s in secoes if s[2]]
        self.lista = [i for s in self.secoes for i in s[2]]
        self.flutuante, self.vazio = flutuante, vazio
        self.sel, self.atual, self.ancora = set(), -1, -1
        self.car.cancelar()
        self._layout()
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum() if ao_fim else 0)
        self.viewport().update()
        self.mudou_selecao.emit()

    def set_cartoes(self, cartoes, largura=300, vazio=('', ''), ao_fim=True):
        self.modo, self.cartoes, self.tam_cartao, self.lista, self.vazio = 'cartoes', cartoes, largura, [], vazio
        self.sel, self.atual = set(), -1
        self.car.cancelar()
        self._layout()
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum() if ao_fim else 0)
        self.viewport().update()
        self.mudou_selecao.emit()

    def definir_tam(self, t):
        t = max(60, min(400, int(t)))
        if t == self.tam:
            return
        ref = self.atual if self.atual >= 0 else self.primeiro_visivel()
        self.tam = t
        self._layout()
        if ref >= 0:
            self.garantir_visivel(ref, centro=True)
        self.viewport().update()

    def selecionados(self):
        return [self.lista[i] for i in sorted(self.sel) if i < len(self.lista)]

    def selecionar(self, idxs, atual=None):
        self.sel = set(i for i in idxs if 0 <= i < len(self.lista))
        self.atual = atual if atual is not None else (max(self.sel) if self.sel else -1)
        self.ancora = self.atual
        self.viewport().update()
        self.mudou_selecao.emit()

    # ---------- geometria
    def margem(self):
        return 20 if self.modo == 'cartoes' else 2

    def _layout(self):
        w = self.viewport().width()
        M = self.margem()
        if self.modo == 'cartoes':
            G = 16
            self.cols = max(1, int((w - 2 * M + G) // (self.tam_cartao + G)))
            self.cel = (w - 2 * M - G * (self.cols - 1)) / self.cols
            rows = math.ceil(len(self.cartoes) / self.cols)
            self.altura = int(M + rows * (self.cel * 0.68 + G) + M)
        else:
            G = self.GAP
            self.cols = max(1, int((w - 2 * M + G) // (self.tam + G)))
            self.cel = (w - 2 * M - G * (self.cols - 1)) / self.cols
            y, ini, self.blocos = 0, 0, []
            for t, s, its in self.secoes:
                hh = 58 if t else 0
                y0 = y + hh
                rows = math.ceil(len(its) / self.cols)
                self.blocos.append((y, y0, ini, len(its), t, s))
                y = y0 + rows * (self.cel + G) + (12 if t else 0)
                ini += len(its)
            self.inis = [b[2] for b in self.blocos]
            self.altura = int(y + M)
        vh = self.viewport().height()
        sb = self.verticalScrollBar()
        sb.setRange(0, max(0, self.altura - vh))
        sb.setPageStep(vh)

    def rect_celula(self, idx):
        """Retângulo da célula em coordenadas do conteúdo."""
        if self.modo == 'cartoes':
            G = 16
            r, c = divmod(idx, self.cols)
            ch = self.cel * 0.68
            return QRectF(self.margem() + c * (self.cel + G), self.margem() + r * (ch + G), self.cel, ch)
        b = self.blocos[bisect_right(self.inis, idx) - 1]
        r, c = divmod(idx - b[2], self.cols)
        G = self.GAP
        return QRectF(self.margem() + c * (self.cel + G), b[1] + r * (self.cel + G), self.cel, self.cel)

    def item_em(self, pos):
        y = pos.y() + self.verticalScrollBar().value()
        x = pos.x()
        if self.modo == 'cartoes':
            for i in range(len(self.cartoes)):
                if self.rect_celula(i).contains(QPointF(x, y)):
                    return i
            return -1
        for b in self.blocos:
            yh, y0, ini, n, _, _ = b
            if y0 <= y < y0 + math.ceil(n / self.cols) * (self.cel + self.GAP):
                r = int((y - y0) // (self.cel + self.GAP))
                c = int((x - self.margem()) // (self.cel + self.GAP))
                if 0 <= c < self.cols:
                    k = r * self.cols + c
                    if k < n and self.rect_celula(ini + k).contains(QPointF(x, y)):
                        return ini + k
        return -1

    def primeiro_visivel(self):
        top = self.verticalScrollBar().value()
        for b in self.blocos:
            yh, y0, ini, n, _, _ = b
            fim = y0 + math.ceil(n / self.cols) * (self.cel + self.GAP)
            if fim > top:
                r = max(0, int((top - y0) // (self.cel + self.GAP)))
                return min(ini + n - 1, ini + r * self.cols)
        return -1

    def garantir_visivel(self, idx, centro=False):
        if not (0 <= idx < max(len(self.lista), len(self.cartoes))):
            return
        r = self.rect_celula(idx)
        sb = self.verticalScrollBar()
        vh = self.viewport().height()
        if centro:
            sb.setValue(int(r.center().y() - vh / 2))
        elif r.top() < sb.value():
            sb.setValue(int(r.top() - (60 if self.modo == 'fotos' else 0)))
        elif r.bottom() > sb.value() + vh:
            sb.setValue(int(r.bottom() - vh + 2))

    def rolar_para_secao(self, k):
        if 0 <= k < len(self.blocos):
            self.verticalScrollBar().setValue(int(self.blocos[k][0]))

    def visiveis(self):
        """Índices das células visíveis agora."""
        top, vh = self.verticalScrollBar().value(), self.viewport().height()
        out = []
        if self.modo == 'cartoes':
            return [i for i in range(len(self.cartoes)) if self.rect_celula(i).intersects(QRectF(0, top, 1e6, vh))]
        for yh, y0, ini, n, _, _ in self.blocos:
            rows = math.ceil(n / self.cols)
            if y0 + rows * (self.cel + self.GAP) < top or yh > top + vh:
                continue
            r0 = max(0, int((top - y0) // (self.cel + self.GAP)))
            r1 = min(rows - 1, int((top + vh - y0) // (self.cel + self.GAP)))
            for r in range(r0, r1 + 1):
                for c in range(self.cols):
                    k = r * self.cols + c
                    if k < n:
                        out.append(ini + k)
        return out

    # ---------- pintura
    def paintEvent(self, e):
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        c = cores()
        p.fillRect(self.viewport().rect(), c['fundo'])
        top = self.verticalScrollBar().value()
        if (self.modo == 'fotos' and not self.lista) or (self.modo == 'cartoes' and not self.cartoes):
            self._pintar_vazio(p, c)
            return
        dpr = self.devicePixelRatioF()
        f = QFont(self.font())
        if self.modo == 'cartoes':
            for i in self.visiveis():
                self._cartao(p, self.rect_celula(i).translated(0, -top), self.cartoes[i], dpr)
            return
        vh = self.viewport().height()
        for yh, y0, ini, n, t, s in self.blocos:
            rows = math.ceil(n / self.cols)
            if y0 + rows * (self.cel + self.GAP) < top or yh > top + vh:
                continue
            if t:
                f.setPixelSize(22)
                f.setWeight(QFont.Bold)
                p.setFont(f)
                p.setPen(c['texto'])
                p.drawText(QRectF(18, yh - top + 10, self.viewport().width() - 36, 28), Qt.AlignLeft | Qt.AlignVCenter, t)
                if s:
                    f.setPixelSize(12)
                    f.setWeight(QFont.Normal)
                    p.setFont(f)
                    p.setPen(c['sub'])
                    p.drawText(QRectF(18, yh - top + 36, self.viewport().width() - 36, 18),
                               Qt.AlignLeft | Qt.AlignVCenter, s)
        for i in self.visiveis():
            self._celula(p, self.rect_celula(i).translated(0, -top), self.lista[i], i in self.sel, dpr, c)
        if self.flutuante:
            self._titulo_flutuante(p)

    def _pintar_vazio(self, p, c):
        t, s = self.vazio
        r = self.viewport().rect()
        f = QFont(self.font())
        f.setPixelSize(22)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(c['sub'])
        p.drawText(QRect(0, r.height() // 2 - 40, r.width(), 32), Qt.AlignCenter, t)
        f.setPixelSize(13)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.drawText(QRect(40, r.height() // 2, r.width() - 80, 60), Qt.AlignHCenter | Qt.TextWordWrap, s)

    def _desenhar_px(self, p, alvo, px, c):
        if px is None or px.isNull():
            p.fillRect(alvo, c['vazio'])
            if px is not None:
                p.drawPixmap(int(alvo.center().x() - 12), int(alvo.center().y() - 12), simbolo('foto', c['sub'], 24))
            return
        s = QSizeF(alvo.size()).scaled(QSizeF(px.size()), Qt.KeepAspectRatio)   # recorte central
        src = QRectF((px.width() - s.width()) / 2, (px.height() - s.height()) / 2, s.width(), s.height())
        p.drawPixmap(alvo, px, src)

    def _celula(self, p, r, item, escolhida, dpr, c):
        px = self.car.obter(item, r.width() * dpr)
        self._desenhar_px(p, r, px, c)
        f = QFont(self.font())
        if item.video or self.dias_restantes:
            g = QLinearGradient(0, r.bottom() - 26, 0, r.bottom())
            g.setColorAt(0, QColor(0, 0, 0, 0))
            g.setColorAt(1, QColor(0, 0, 0, 140))
            p.fillRect(QRectF(r.left(), r.bottom() - 26, r.width(), 26), g)
            f.setPixelSize(11)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(Qt.white)
            if item.video:
                p.drawText(r.adjusted(4, 0, -6, -4), Qt.AlignRight | Qt.AlignBottom, duracao_texto(item.duracao))
            if self.dias_restantes:
                d = self.dias_restantes(item)
                p.drawText(r.adjusted(6, 0, -4, -4), Qt.AlignLeft | Qt.AlignBottom,
                           f'{d} dia' + ('s' if d != 1 else ''))
        if item.caminho in self.bib.favoritas and r.width() >= 50:
            p.drawPixmap(int(r.left() + 5), int(r.bottom() - 19), simbolo('coracao-cheio', Qt.white, 14))
        if escolhida:
            p.setPen(QPen(AZUL, 3.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(1.75, 1.75, -1.75, -1.75))

    def _cartao(self, p, r, cartao, dpr):
        titulo, sub, capa = cartao[0], cartao[1], cartao[2]
        cam = QPainterPath()
        cam.addRoundedRect(r, 12, 12)
        p.save()
        p.setClipPath(cam)
        self._desenhar_px(p, r, self.car.obter(capa, 641) if capa else None, cores())
        g = QLinearGradient(0, r.top(), 0, r.top() + 90)
        g.setColorAt(0, QColor(0, 0, 0, 150))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 90), g)
        f = QFont(self.font())
        f.setPixelSize(22 if r.width() > 340 else 18)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(Qt.white)
        p.drawText(r.adjusted(16, 12, -16, 0), Qt.AlignLeft | Qt.AlignTop, titulo)
        f.setPixelSize(12)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 220))
        p.drawText(r.adjusted(16, 44 if r.width() > 340 else 38, -16, 0), Qt.AlignLeft | Qt.AlignTop, sub)
        p.restore()

    def _titulo_flutuante(self, p):
        i = self.primeiro_visivel()
        if i < 0:
            return
        g = QLinearGradient(0, 0, 0, 74)
        g.setColorAt(0, QColor(0, 0, 0, 120))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRect(0, 0, self.viewport().width(), 74), g)
        d = self.lista[i].data
        f = QFont(self.font())
        f.setPixelSize(22)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(Qt.white)
        p.drawText(QRect(18, 10, self.viewport().width() - 36, 30), Qt.AlignLeft | Qt.AlignVCenter, data_curta(d))

    # ---------- eventos
    def resizeEvent(self, e):
        ref = self.primeiro_visivel() if self.modo == 'fotos' else -1
        no_fim = self.verticalScrollBar().value() >= self.verticalScrollBar().maximum() - 2
        self._layout()
        if no_fim:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
        elif ref >= 0:
            self.garantir_visivel(ref)

    def scrollContentsBy(self, dx, dy):
        self.car.cancelar()                 # o que saiu da tela não precisa mais carregar
        self.viewport().update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier and self.modo == 'fotos':
            self.definir_tam(self.tam * (1.12 if e.angleDelta().y() > 0 else 1 / 1.12))
            self.window().sincronizar_zoom() if hasattr(self.window(), 'sincronizar_zoom') else None
            return
        super().wheelEvent(e)

    def mousePressEvent(self, e):
        self.setFocus()
        i = self.item_em(e.pos())
        self._press, self._press_idx = e.pos(), i
        if self.modo == 'cartoes':
            return
        mod = e.modifiers()
        if i < 0:
            if e.button() == Qt.LeftButton and not mod:
                self.selecionar([])
            return
        if e.button() == Qt.RightButton:
            if i not in self.sel:
                self.selecionar([i], i)
            self.menu.emit(e.globalPos())
            return
        if mod & Qt.ControlModifier:
            self.sel ^= {i}
            self.atual, self.ancora = i, i
        elif mod & Qt.ShiftModifier and self.ancora >= 0:
            a, b = sorted((self.ancora, i))
            self.sel = set(range(a, b + 1))
            self.atual = i
        elif i not in self.sel:
            self.sel, self.atual, self.ancora = {i}, i, i
        else:
            self.atual = i
        self.viewport().update()
        self.mudou_selecao.emit()

    def mouseReleaseEvent(self, e):
        i = self.item_em(e.pos())
        if self.modo == 'cartoes':
            if e.button() == Qt.LeftButton and i >= 0 and i == self._press_idx:
                self.cartao.emit(self.cartoes[i])
        elif e.button() == Qt.LeftButton and not e.modifiers() and i >= 0 and i == self._press_idx \
                and len(self.sel) > 1:
            self.selecionar([i], i)
        self._press = None

    def mouseDoubleClickEvent(self, e):
        i = self.item_em(e.pos())
        if self.modo == 'fotos' and i >= 0:
            self.abrir.emit(i)

    def mouseMoveEvent(self, e):
        if (self._press is None or not (e.buttons() & Qt.LeftButton) or self.modo != 'fotos'
                or self._press_idx not in self.sel
                or (e.pos() - self._press).manhattanLength() < QApplication.startDragDistance()):
            return
        self._press = None
        itens = self.selecionados()
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.caminho) for i in itens])
        md.setData(Lateral.MIME, json.dumps([i.caminho for i in itens]).encode())
        drag = QDrag(self)
        drag.setMimeData(md)
        px = self.car.cache.get(self.car.chave(itens[-1], 128))
        if px is not None and not px.isNull():
            drag.setPixmap(px.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        drag.exec_(Qt.CopyAction)

    def keyPressEvent(self, e):
        k = e.key()
        if self.modo != 'fotos' or not self.lista:
            return super().keyPressEvent(e)
        if k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if self.atual >= 0:
                self.abrir.emit(self.atual)
            return
        passos = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -self.cols, Qt.Key_Down: self.cols}
        if k in passos:
            atual = self.atual if self.atual >= 0 else (len(self.lista) - 1 if passos[k] < 0 else 0)
            novo = max(0, min(len(self.lista) - 1, atual + passos[k] if self.atual >= 0 else atual))
            if e.modifiers() & Qt.ShiftModifier and self.ancora >= 0:
                a, b = sorted((self.ancora, novo))
                self.sel = set(range(a, b + 1))
                self.atual = novo
            else:
                self.sel, self.atual, self.ancora = {novo}, novo, novo
            self.garantir_visivel(novo)
            self.viewport().update()
            self.mudou_selecao.emit()
            return
        if k == Qt.Key_Home:
            self.verticalScrollBar().setValue(0)
            return
        if k == Qt.Key_End:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
            return
        super().keyPressEvent(e)


# ---------------------------------------------------------------- foto aberta e edição
class Visor(QWidget):
    fechar = pyqtSignal()
    navegar = pyqtSignal(int)
    editar = pyqtSignal()
    mudou = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.item, self.base, self.img, self.ed = None, QImage(), QImage(), {}
        self.editando, self.aba, self.corte, self.proporcao = False, 'ajustar', None, None
        self._red, self._red_alvo, self._alvo = QImage(), 0, QRectF()
        self._arrasto = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(300, 200)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self.renderizar)
        self.info = PainelInfo(self)
        self.info.hide()

    def definir(self, item, ed):
        self.item, self.ed = item, dict(ed or {})
        if item is None:
            self.base = QImage()
        elif item.video:
            self.base = quadro_video(item.caminho, 1080, item.duracao)
        else:
            self.base = ler_imagem(item.caminho, 2560)
        self._red_alvo = 0
        self.corte = None
        self.renderizar()
        if self.info.isVisible():
            self.info.mostrar(item, self)

    def reduzida(self):
        """A base reduzida ao tamanho da tela do visor: os ajustes ficam rápidos."""
        alvo = int(max(self.width(), self.height(), 600) * self.devicePixelRatioF())
        if alvo != self._red_alvo:
            self._red_alvo = alvo
            b = self.base
            if not b.isNull() and max(b.width(), b.height()) > alvo:
                self._red = b.scaled(alvo, alvo, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            else:
                self._red = b
        return self._red

    def agendar(self):
        self._timer.start()

    def renderizar(self):
        cortando = self.editando and self.aba == 'cortar'
        self.img = renderizar(self.reduzida(), self.ed, sem_corte=cortando)
        self.update()
        self.mudou.emit()

    # ---------- corte
    def razao_normalizada(self):
        """Proporção do corte em coordenadas normalizadas (0–1) da imagem girada."""
        if not self.proporcao or self.img.isNull():
            return None
        W, H = self.img.width(), self.img.height()
        rp = W / H if self.proporcao == 'orig' else self.proporcao
        return rp * H / W

    def definir_proporcao(self, valor):
        self.proporcao = valor
        rn = self.razao_normalizada()
        if rn and self.corte:
            x, y, w, h = self.corte
            cx, cy = x + w / 2, y + h / 2
            if w / h > rn:
                w = h * rn
            else:
                h = w / rn
            if w > 1:
                w, h = 1, 1 / rn
            if h > 1:
                w, h = rn, 1
            x = min(max(0, cx - w / 2), 1 - w)
            y = min(max(0, cy - h / 2), 1 - h)
            self.corte = [x, y, w, h]
        self.update()

    def _norm(self, pos):
        a = self._alvo
        if a.width() <= 0:
            return 0, 0
        return (min(1, max(0, (pos.x() - a.left()) / a.width())), min(1, max(0, (pos.y() - a.top()) / a.height())))

    def _rect_corte(self):
        a = self._alvo
        x, y, w, h = self.corte
        return QRectF(a.left() + x * a.width(), a.top() + y * a.height(), w * a.width(), h * a.height())

    # ---------- pintura
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        p.fillRect(self.rect(), c['visor'])
        if self.img.isNull():
            p.setPen(c['sub'])
            p.drawText(self.rect(), Qt.AlignCenter, 'Não foi possível abrir este item.' if self.item else '')
            return
        m = 40 if self.editando else 12
        area = QRectF(self.rect()).adjusted(m, m, -m, -m)
        s = QSizeF(self.img.size()).scaled(area.size(), Qt.KeepAspectRatio)
        if s.width() > self.img.width() / self.devicePixelRatioF() and not self.editando:
            s = QSizeF(self.img.size()) / self.devicePixelRatioF()            # não amplia fotos pequenas
        self._alvo = QRectF(area.center().x() - s.width() / 2, area.center().y() - s.height() / 2, s.width(), s.height())
        p.drawImage(self._alvo, self.img)
        if self.item and self.item.video:
            r = QRectF(self._alvo.center().x() - 34, self._alvo.center().y() - 34, 68, 68)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawEllipse(r)
            p.drawPixmap(int(r.left() + 20), int(r.top() + 18), simbolo('play', Qt.white, 32))
        if self.editando and self.aba == 'cortar' and self.corte:
            rc = self._rect_corte()
            fora = QPainterPath()
            fora.addRect(self._alvo)
            dentro = QPainterPath()
            dentro.addRect(rc)
            p.fillPath(fora.subtracted(dentro), QColor(0, 0, 0, 140))
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for k in (1, 2):
                p.drawLine(QPointF(rc.left() + rc.width() * k / 3, rc.top()),
                           QPointF(rc.left() + rc.width() * k / 3, rc.bottom()))
                p.drawLine(QPointF(rc.left(), rc.top() + rc.height() * k / 3),
                           QPointF(rc.right(), rc.top() + rc.height() * k / 3))
            p.setPen(QPen(Qt.white, 1.5))
            p.drawRect(rc)
            p.setPen(QPen(Qt.white, 4, Qt.SolidLine, Qt.SquareCap))
            L = 16
            for cx, cy, sx, sy in ((rc.left(), rc.top(), 1, 1), (rc.right(), rc.top(), -1, 1),
                                   (rc.left(), rc.bottom(), 1, -1), (rc.right(), rc.bottom(), -1, -1)):
                p.drawLine(QPointF(cx, cy), QPointF(cx + sx * L, cy))
                p.drawLine(QPointF(cx, cy), QPointF(cx, cy + sy * L))

    def resizeEvent(self, e):
        if self.width() * self.devicePixelRatioF() > self._red_alvo or self.height() > self._red_alvo:
            self.agendar()
        self.info.posicionar()

    # ---------- mouse e teclado
    def mousePressEvent(self, e):
        self.setFocus()
        if not (self.editando and self.aba == 'cortar' and self.corte) or e.button() != Qt.LeftButton:
            return
        rc = self._rect_corte()
        pos = QPointF(e.pos())
        for nome, q in (('se', rc.topLeft()), ('sd', rc.topRight()), ('ie', rc.bottomLeft()), ('id', rc.bottomRight())):
            if (pos - q).manhattanLength() < 22:
                x, y, w, h = self.corte
                fixo = {'se': (x + w, y + h), 'sd': (x, y + h), 'ie': (x + w, y), 'id': (x, y)}[nome]
                self._arrasto = ('canto', fixo)
                return
        if rc.contains(pos):
            self._arrasto = ('mover', self._norm(pos), list(self.corte))

    def mouseMoveEvent(self, e):
        a = self._arrasto
        if not a or not (e.buttons() & Qt.LeftButton):
            return
        mx, my = self._norm(QPointF(e.pos()))
        if a[0] == 'mover':
            (px, py), (x, y, w, h) = a[1], a[2]
            x = min(max(0, x + mx - px), 1 - w)
            y = min(max(0, y + my - py), 1 - h)
            self.corte = [x, y, w, h]
        else:
            fx, fy = a[1]
            w, h = max(0.04, abs(mx - fx)), max(0.04, abs(my - fy))
            rn = self.razao_normalizada()
            if rn:
                if w / h > rn:
                    w = h * rn
                else:
                    h = w / rn
            sx, sy = (1 if mx >= fx else -1), (1 if my >= fy else -1)
            w = min(w, 1 - fx if sx > 0 else fx)
            h = min(h, 1 - fy if sy > 0 else fy)
            if rn:
                if w / h > rn:
                    w = h * rn
                else:
                    h = w / rn
            x = fx if sx > 0 else fx - w
            y = fy if sy > 0 else fy - h
            self.corte = [x, y, w, h]
        self.update()

    def mouseReleaseEvent(self, e):
        self._arrasto = None

    def mouseDoubleClickEvent(self, e):
        if self.item and self.item.video and not self.editando:
            subprocess.Popen(['xdg-open', self.item.caminho], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def keyPressEvent(self, e):
        k = e.key()
        if self.editando:
            if k == Qt.Key_Escape:
                self.window().cancelar_edicao()
            elif k in (Qt.Key_Return, Qt.Key_Enter):
                self.window().concluir_edicao()
            return
        if k in (Qt.Key_Escape, Qt.Key_Space):
            self.fechar.emit()
        elif k == Qt.Key_Left:
            self.navegar.emit(-1)
        elif k == Qt.Key_Right:
            self.navegar.emit(1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.editar.emit()
        else:
            super().keyPressEvent(e)


class PainelInfo(QWidget):
    """ⓘ: data, câmera, dimensões e arquivo, num cartão translúcido sobre a foto."""

    def __init__(self, pai):
        super().__init__(pai)
        self.linhas = []
        self.setFixedWidth(280)

    def mostrar(self, item, visor):
        if item is None:
            self.linhas = []
        else:
            mp = item.largura * item.altura / 1e6
            self.linhas = [('', item.nome), ('Data', f'{data_longa(item.data)} às {item.data:%H:%M}')]
            if item.camera:
                self.linhas.append(('Câmera', item.camera))
            if item.largura:
                self.linhas.append(('Dimensões', f'{item.largura} × {item.altura}' +
                                    (f' ({mp:.1f} MP)'.replace('.', ',') if mp >= 0.1 else '')))
            if item.video:
                self.linhas.append(('Duração', duracao_texto(item.duracao)))
            self.linhas += [('Tamanho', tamanho_legivel(item.tamanho)), ('Pasta', os.path.dirname(item.caminho))]
        self.setFixedHeight(28 + 40 * len(self.linhas))
        self.posicionar()
        self.update()

    def posicionar(self):
        pai = self.parentWidget()
        self.move(pai.width() - self.width() - 16, 16)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        escuro = tema_escuro()
        c = cores()
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        p.fillPath(cam, QColor(44, 44, 47, 235) if escuro else QColor(250, 250, 252, 240))
        p.setPen(c['linha'])
        p.drawPath(cam)
        f = QFont(self.font())
        y = 14
        for rot, val in self.linhas:
            if rot:
                f.setPixelSize(11)
                f.setWeight(QFont.Normal)
                p.setFont(f)
                p.setPen(c['sub'])
                p.drawText(QRect(16, y, self.width() - 32, 16), Qt.AlignLeft, rot)
            f.setPixelSize(15 if not rot else 13)
            f.setWeight(QFont.Bold if not rot else QFont.Normal)
            p.setFont(f)
            p.setPen(c['texto'])
            fm = QFontMetrics(f)
            p.drawText(QRect(16, y + (0 if not rot else 16), self.width() - 32, 22), Qt.AlignLeft,
                       fm.elidedText(val, Qt.ElideMiddle, self.width() - 32))
            y += 40


class GradeFiltros(QWidget):
    """Prévias dos filtros, duas por linha."""
    escolhido = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.previas, self.atual = [], 'Original'
        self.setFixedHeight(5 * 118 + 8)
        self.setCursor(Qt.PointingHandCursor)

    def definir(self, img, atual):
        self.atual = atual or 'Original'
        base = img.scaled(96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) if not img.isNull() else img
        self.previas = [(n, QPixmap.fromImage(ajustar(base, **{**{'luz': 0, 'cor': 0, 'pb': 0}, **prm})))
                        for n, prm in FILTROS]
        self.update()

    def _rect(self, k):
        r, c = divmod(k, 2)
        w = (self.width() - 12) / 2
        return QRectF(4 + c * (w + 4), 4 + r * 118, w, 114)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        c = cores()
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        for k, (n, px) in enumerate(self.previas):
            r = self._rect(k)
            q = QRectF(r.center().x() - 42, r.top() + 4, 84, 84)
            if not px.isNull():
                s = QSizeF(q.size()).scaled(QSizeF(px.size()), Qt.KeepAspectRatio)
                p.drawPixmap(q, px, QRectF((px.width() - s.width()) / 2, (px.height() - s.height()) / 2,
                                           s.width(), s.height()))
            if n == self.atual:
                p.setPen(QPen(AZUL, 3))
                p.drawRoundedRect(q.adjusted(-2, -2, 2, 2), 4, 4)
            p.setPen(c['texto'])
            p.drawText(QRectF(r.left(), q.bottom() + 4, r.width(), 18), Qt.AlignCenter, n)

    def mousePressEvent(self, e):
        for k, (n, _) in enumerate(self.previas):
            if self._rect(k).contains(QPointF(e.pos())):
                self.atual = n
                self.update()
                self.escolhido.emit(n)
                return


class PainelEdicao(QWidget):
    """Painel à direita no modo Editar: Ajustar, Filtros e Cortar."""
    mudou = pyqtSignal()

    def __init__(self, visor):
        super().__init__()
        self.visor = visor
        self.setFixedWidth(272)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(10)
        self.paginas = QStackedWidget()
        v.addWidget(self.paginas, 1)
        # Ajustar
        pg = QWidget()
        a = QVBoxLayout(pg)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(6)
        self.sliders, self.rotulos = {}, []
        for chave, nome, minimo in (('luz', 'Luz', -100), ('cor', 'Cor', -100), ('pb', 'Preto e Branco', 0)):
            h = QHBoxLayout()
            ic = QLabel()
            ic.setFixedSize(20, 20)
            t = QLabel(nome)
            val = QLabel('0')
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(ic)
            h.addWidget(t, 1)
            h.addWidget(val)
            a.addLayout(h)
            s = QSlider(Qt.Horizontal)
            s.setRange(minimo, 100)
            s.valueChanged.connect(lambda x, k=chave, l=val: self._slider(k, x, l))
            a.addWidget(s)
            a.addSpacing(10)
            self.sliders[chave] = s
            self.rotulos += [(t, 'texto'), (val, 'sub')]
            ic.setProperty('simb', {'luz': 'sol', 'cor': 'cor', 'pb': 'pb'}[chave])
            self.rotulos.append((ic, 'icone'))
        self.b_redef = QPushButton('Redefinir Ajustes')
        self.b_redef.clicked.connect(self.redefinir_ajustes)
        a.addWidget(self.b_redef)
        a.addStretch(1)
        self.paginas.addWidget(pg)
        # Filtros
        self.filtros = GradeFiltros()
        self.filtros.escolhido.connect(self._filtro)
        pf = QWidget()
        fl = QVBoxLayout(pf)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.filtros)
        fl.addStretch(1)
        self.paginas.addWidget(pf)
        # Cortar
        pc = QWidget()
        cl = QVBoxLayout(pc)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        t = QLabel('Proporção')
        self.rotulos.append((t, 'texto'))
        cl.addWidget(t)
        self.proporcao = QComboBox()
        for n, _ in PROPORCOES:
            self.proporcao.addItem(n)
        self.proporcao.currentIndexChanged.connect(lambda i: self.visor.definir_proporcao(PROPORCOES[i][1]))
        cl.addWidget(self.proporcao)
        self.b_girar = QPushButton('Girar (⌘R)')
        self.b_girar.clicked.connect(lambda: self.window().girar())
        cl.addWidget(self.b_girar)
        self.b_redef_corte = QPushButton('Redefinir Corte')
        self.b_redef_corte.clicked.connect(self.redefinir_corte)
        cl.addWidget(self.b_redef_corte)
        dica = QLabel('Arraste os cantos para cortar e o meio para mover.')
        dica.setWordWrap(True)
        self.rotulos.append((dica, 'sub'))
        cl.addWidget(dica)
        cl.addStretch(1)
        self.paginas.addWidget(pc)
        self.estilo()

    def estilo(self):
        c = cores()
        for w, k in self.rotulos:
            if k == 'icone':
                w.setPixmap(simbolo(w.property('simb'), c['sub'], 18))
            else:
                w.setStyleSheet(f'color: {css(c[k])}; font-size: {13 if k == "texto" else 12}px;'
                                f'{"font-weight: 600;" if k == "texto" else ""} background: transparent;')

    def paintEvent(self, e):
        p = QPainter(self)
        c = cores()
        p.fillRect(self.rect(), c['lateral'])
        p.setPen(c['linha'])
        p.drawLine(0, 0, 0, self.height())

    def carregar(self):
        ed = self.visor.ed
        for k, s in self.sliders.items():
            s.blockSignals(True)
            s.setValue(int(ed.get(k, 0)))
            s.blockSignals(False)
        for k, s in self.sliders.items():
            self._rotulo_de(k).setText(str(s.value()))
        self.filtros.definir(renderizar(self.visor.base, {'girar': ed.get('girar', 0), 'corte': ed.get('corte')}),
                             ed.get('filtro'))
        self.proporcao.blockSignals(True)
        self.proporcao.setCurrentIndex(0)
        self.proporcao.blockSignals(False)

    def _rotulo_de(self, chave):
        i = list(self.sliders).index(chave)
        return self.rotulos[i * 3 + 1][0]

    def _slider(self, chave, x, rotulo):
        rotulo.setText(str(x))
        if x:
            self.visor.ed[chave] = x
        else:
            self.visor.ed.pop(chave, None)
        self.visor.agendar()

    def _filtro(self, nome):
        if nome == 'Original':
            self.visor.ed.pop('filtro', None)
        else:
            self.visor.ed['filtro'] = nome
        self.visor.agendar()

    def redefinir_ajustes(self):
        for k in self.sliders:
            self.sliders[k].setValue(0)

    def redefinir_corte(self):
        self.visor.corte = [0.0, 0.0, 1.0, 1.0]
        self.proporcao.setCurrentIndex(0)
        self.visor.update()


# ---------------------------------------------------------------- diálogos
class DialogoPastas(QDialog):
    def __init__(self, pai, pastas, mesa):
        super().__init__(pai)
        self.setWindowTitle('Pastas da Biblioteca')
        self.resize(480, 340)
        v = QVBoxLayout(self)
        v.addWidget(QLabel('O Fotos mostra as fotos e vídeos destas pastas, sem copiar nada:'))
        self.lista = QListWidget()
        self.lista.addItems(pastas)
        v.addWidget(self.lista, 1)
        h = QHBoxLayout()
        b = QPushButton('Adicionar…')
        b.clicked.connect(self._adicionar)
        h.addWidget(b)
        b = QPushButton('Remover')
        b.clicked.connect(lambda: self.lista.takeItem(self.lista.currentRow()))
        h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        self.mesa = QCheckBox('Incluir as capturas de tela da Mesa')
        self.mesa.setChecked(bool(mesa))
        v.addWidget(self.mesa)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _adicionar(self):
        d = QFileDialog.getExistingDirectory(self, 'Adicionar Pasta', pasta_imagens())
        if d:
            self.lista.addItem(d)

    def pastas(self):
        return [self.lista.item(i).text() for i in range(self.lista.count())]


class DialogoImportar(QDialog):
    def __init__(self, pai):
        super().__init__(pai)
        self.setWindowTitle('Importar')
        self.resize(440, 300)
        self.escolha = None
        v = QVBoxLayout(self)
        self.origens = origens_camera()
        v.addWidget(QLabel('Câmeras e cartões conectados:' if self.origens else
                           'Nenhuma câmera ou cartão com pasta DCIM conectado.'))
        self.lista = QListWidget()
        for nome, d in self.origens:
            self.lista.addItem(f'{nome}  —  {d}')
        if self.origens:
            self.lista.setCurrentRow(0)
        self.lista.itemDoubleClicked.connect(lambda *_: self._aceitar())
        v.addWidget(self.lista, 1)
        v.addWidget(QLabel(f'As fotos são copiadas para {destino_importacao()}/AAAA/MM.\nDuplicatas são puladas.'))
        h = QHBoxLayout()
        b = QPushButton('Outra Pasta…')
        b.clicked.connect(self._pasta)
        h.addWidget(b)
        h.addStretch(1)
        b = QPushButton('Cancelar')
        b.clicked.connect(self.reject)
        h.addWidget(b)
        self.b_ok = QPushButton('Importar Tudo')
        self.b_ok.setDefault(True)
        self.b_ok.setEnabled(bool(self.origens))
        self.b_ok.clicked.connect(self._aceitar)
        h.addWidget(self.b_ok)
        v.addLayout(h)

    def _pasta(self):
        d = QFileDialog.getExistingDirectory(self, 'Importar de', os.path.expanduser('~'))
        if d:
            self.escolha = d
            self.accept()

    def _aceitar(self):
        r = self.lista.currentRow()
        if 0 <= r < len(self.origens):
            self.escolha = self.origens[r][1]
            self.accept()


# ---------------------------------------------------------------- janela
class _SinaisVarredura(QObject):
    progresso = pyqtSignal(int, int)
    fim = pyqtSignal(int, int)


class Fotos(QMainWindow):
    VISTAS = ['anos', 'meses', 'dias', 'todas']

    def __init__(self, bib=None, varrer=True):
        super().__init__()
        self.setWindowTitle('Fotos')
        self.resize(1200, 780)
        self.setMinimumSize(760, 480)
        self.bib = bib or Biblioteca()
        self.bib.carregar()
        self.car = Carregador(self.bib)
        self.secao, self.vista, self.extra = 'biblioteca', 'todas', None
        self.pos_visor = -1
        self._varrendo = False
        self._ult_recarga = 0
        self.sv = _SinaisVarredura()
        self.sv.progresso.connect(self._progresso_varredura)
        self.sv.fim.connect(self._fim_varredura)
        self._montar()
        self._menus()
        self.estilo()
        self.mostrar_secao('biblioteca')
        self.grade.setFocus()
        if varrer:
            QTimer.singleShot(200, self.varrer_fundo)

    # ---------- montagem
    def _montar(self):
        central = Fundo()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.lateral = Lateral()
        self.lateral.definir(self.bib.albuns)
        self.lateral.escolhido.connect(self.mostrar_secao)
        self.lateral.menu.connect(self._menu_lateral)
        self.lateral.renomear.connect(lambda k: self.renomear_album(k[6:]))
        self.lateral.soltar.connect(lambda k, cs: self.adicionar_ao_album(k[6:], cs))
        self.lateral.novo_album.connect(lambda: self.novo_album())
        h.addWidget(self.lateral)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        h.addLayout(col, 1)
        self.barra = Faixa()
        self.barra.setFixedHeight(52)
        bh = QHBoxLayout(self.barra)
        bh.setContentsMargins(10, 0, 14, 0)
        bh.setSpacing(6)
        # grupo da grade
        self.g_grade = QWidget()
        gh = QHBoxLayout(self.g_grade)
        gh.setContentsMargins(0, 0, 0, 0)
        gh.setSpacing(6)
        self.b_lateral = Botao('lateral', 'Mostrar/Ocultar Barra Lateral (⌥⌘S)')
        self.b_lateral.clicado.connect(self.alternar_lateral)
        gh.addWidget(self.b_lateral)
        self.b_voltar_lista = Botao('voltar', 'Voltar')
        self.b_voltar_lista.clicado.connect(self.voltar_extra)
        gh.addWidget(self.b_voltar_lista)
        self.t_secao = QLabel()
        gh.addWidget(self.t_secao)
        gh.addStretch(1)
        self.seg = Segmentos(['Anos', 'Meses', 'Dias', 'Todas as Fotos'])
        self.seg.definir(3)
        self.seg.mudou.connect(lambda i: self.mudar_vista(self.VISTAS[i]))
        gh.addWidget(self.seg)
        gh.addStretch(1)
        self.b_recuperar = BotaoTexto('Recuperar')
        self.b_recuperar.clicado.connect(lambda: self.recuperar())
        self.b_apagar_def = BotaoTexto('Apagar')
        self.b_apagar_def.clicado.connect(lambda: self.apagar_definitivamente())
        gh.addWidget(self.b_recuperar)
        gh.addWidget(self.b_apagar_def)
        self.b_menos = Botao('menos', 'Diminuir (⌘−)')
        self.b_menos.clicado.connect(lambda: self.zoom(-1))
        self.zoom_s = QSlider(Qt.Horizontal)
        self.zoom_s.setRange(60, 400)
        self.zoom_s.setFixedWidth(90)
        self.zoom_s.setValue(150)
        self.zoom_s.valueChanged.connect(lambda v: self.grade.definir_tam(v))
        self.b_mais = Botao('mais', 'Aumentar (⌘+)')
        self.b_mais.clicado.connect(lambda: self.zoom(1))
        for w in (self.b_menos, self.zoom_s, self.b_mais):
            gh.addWidget(w)
        self.busca = QLineEdit()
        self.busca.setPlaceholderText('Buscar')
        self.busca.setClearButtonEnabled(True)
        self.busca.setFixedWidth(190)
        self.busca.addAction(QAction(QIcon(simbolo('buscar', QColor(140, 140, 146), 16)), '', self.busca),
                             QLineEdit.LeadingPosition)
        self._t_busca = QTimer(self)
        self._t_busca.setSingleShot(True)
        self._t_busca.setInterval(250)
        self._t_busca.timeout.connect(self.montar_grade)
        self.busca.textChanged.connect(lambda _: self._t_busca.start())
        gh.addWidget(self.busca)
        bh.addWidget(self.g_grade)
        # grupo do visor
        self.g_visor = QWidget()
        vh = QHBoxLayout(self.g_visor)
        vh.setContentsMargins(0, 0, 0, 0)
        vh.setSpacing(4)
        self.b_voltar = Botao('voltar', 'Voltar (Esc)')
        self.b_voltar.clicado.connect(self.fechar_visor)
        vh.addWidget(self.b_voltar)
        self.t_visor = QLabel()
        vh.addWidget(self.t_visor)
        vh.addStretch(1)
        self.b_fav = Botao('coracao', 'Favorita (.)')
        self.b_fav.clicado.connect(lambda: self.favoritar())
        self.b_info = Botao('info', 'Informações (⌘I)')
        self.b_info.clicado.connect(self.alternar_info)
        self.b_girar = Botao('girar', 'Girar (⌘R)')
        self.b_girar.clicado.connect(lambda: self.girar())
        self.b_editar = BotaoTexto('Editar')
        self.b_editar.clicado.connect(self.entrar_edicao)
        for w in (self.b_fav, self.b_info, self.b_girar, self.b_editar):
            vh.addWidget(w)
        bh.addWidget(self.g_visor)
        # grupo da edição
        self.g_edicao = QWidget()
        eh = QHBoxLayout(self.g_edicao)
        eh.setContentsMargins(0, 0, 0, 0)
        eh.setSpacing(6)
        self.b_reverter = BotaoTexto('Reverter para o Original')
        self.b_reverter.clicado.connect(self.reverter_edicao)
        eh.addWidget(self.b_reverter)
        eh.addStretch(1)
        self.seg_ed = Segmentos(['Ajustar', 'Filtros', 'Cortar'])
        self.seg_ed.mudou.connect(lambda i: self.mudar_aba(['ajustar', 'filtros', 'cortar'][i]))
        eh.addWidget(self.seg_ed)
        eh.addStretch(1)
        self.b_cancelar = BotaoTexto('Cancelar')
        self.b_cancelar.clicado.connect(self.cancelar_edicao)
        self.b_pronto = BotaoTexto('Pronto', primario=True)
        self.b_pronto.clicado.connect(self.concluir_edicao)
        eh.addWidget(self.b_cancelar)
        eh.addWidget(self.b_pronto)
        bh.addWidget(self.g_edicao)
        col.addWidget(self.barra)
        # páginas
        self.paginas = QStackedWidget()
        self.grade = Grade(self.car, self.bib)
        self.grade.abrir.connect(self.abrir_visor)
        self.grade.cartao.connect(self.abrir_cartao)
        self.grade.menu.connect(self._menu_grade)
        self.paginas.addWidget(self.grade)
        pv = Fundo('visor')
        ph = QHBoxLayout(pv)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(0)
        self.visor = Visor()
        self.visor.fechar.connect(self.fechar_visor)
        self.visor.navegar.connect(self.navegar)
        self.visor.editar.connect(self.entrar_edicao)
        ph.addWidget(self.visor, 1)
        self.painel = PainelEdicao(self.visor)
        self.painel.hide()
        ph.addWidget(self.painel)
        self.paginas.addWidget(pv)
        self.p_visor = pv
        col.addWidget(self.paginas, 1)
        self.setCentralWidget(central)
        self._modo_barra('grade')

    def _modo_barra(self, modo):
        self.g_grade.setVisible(modo == 'grade')
        self.g_visor.setVisible(modo == 'visor')
        self.g_edicao.setVisible(modo == 'edicao')

    def _menus(self):
        def acao(menu, nome, atalho, f, extra=()):
            a = QAction(nome, self)
            if atalho:
                a.setShortcuts([QKeySequence(atalho)] + [QKeySequence(x) for x in extra])
                a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(lambda *_: f())
            menu.addAction(a)
            self.addAction(a)
            return a
        m = self.menuBar().addMenu('Arquivo')
        acao(m, 'Novo Álbum', 'Ctrl+N', lambda: self.novo_album())
        m.addSeparator()
        acao(m, 'Importar…', 'Ctrl+Shift+I', self.escolher_importar)
        acao(m, 'Exportar…', 'Ctrl+Shift+E', lambda: self.exportar())
        m.addSeparator()
        acao(m, marca.texto('Mostrar {no:finder}'), 'Ctrl+Shift+R', self.mostrar_no_finder)
        acao(m, 'Pastas da Biblioteca…', None, self.configurar_pastas)
        acao(m, 'Atualizar Biblioteca', None, self.varrer_fundo)
        m.addSeparator()
        acao(m, 'Fechar Janela', 'Ctrl+W', self.close)
        acao(m, 'Sair do Fotos', 'Ctrl+Q', self.close)
        m = self.menuBar().addMenu('Editar')
        acao(m, 'Selecionar Tudo', 'Ctrl+A', self.selecionar_tudo)
        m.addSeparator()
        self.a_apagar = acao(m, 'Apagar Foto', 'Ctrl+Backspace', lambda: self.apagar(), ['Ctrl+Delete'])
        self.a_remover = acao(m, 'Remover do Álbum', 'Backspace', self.remover_do_album_atual, ['Delete'])
        m.addSeparator()
        acao(m, 'Buscar', 'Ctrl+F', lambda: (self.fechar_visor(), self.busca.setFocus(), self.busca.selectAll()))
        m = self.menuBar().addMenu('Imagem')
        acao(m, 'Favorita', '.', lambda: self.favoritar())
        acao(m, 'Girar no Sentido Horário', 'Ctrl+R', lambda: self.girar(90))
        acao(m, 'Girar no Sentido Anti-horário', 'Ctrl+Alt+R', lambda: self.girar(270))
        m.addSeparator()
        acao(m, 'Editar', None, self.entrar_edicao)
        acao(m, 'Reverter para o Original', None, self.reverter_para_original)
        acao(m, 'Mostrar Informações', 'Ctrl+I', self.alternar_info)
        m.addSeparator()
        acao(m, 'Usar como Plano de Fundo', None, lambda: self.usar_como_fundo())
        m = self.menuBar().addMenu('Visualizar')
        for k, (n, v) in enumerate(zip(['Anos', 'Meses', 'Dias', 'Todas as Fotos'], self.VISTAS)):
            acao(m, n, f'Ctrl+{k + 1}', lambda v=v: (self.mostrar_secao('biblioteca'), self.mudar_vista(v)))
        m.addSeparator()
        acao(m, 'Aumentar', 'Ctrl++', lambda: self.zoom(1), ['Ctrl+='])
        acao(m, 'Diminuir', 'Ctrl+-', lambda: self.zoom(-1))
        m.addSeparator()
        acao(m, 'Mostrar/Ocultar Barra Lateral', 'Ctrl+Alt+S', self.alternar_lateral)
        m = self.menuBar().addMenu('Janela')
        acao(m, 'Minimizar', 'Ctrl+M', self.showMinimized)
        acao(m, 'Zoom', None, lambda: self.showNormal() if self.isMaximized() else self.showMaximized())

    def estilo(self):
        c = cores()
        self.setStyleSheet(f"""
            QLineEdit {{ background: {css(c['campo'])}; border: none; border-radius: 7px; padding: 5px 6px;
                color: {css(c['texto'])}; font-size: 13px; }}
        """)
        self.t_secao.setStyleSheet(f'color: {css(c["texto"])}; font-size: 15px; font-weight: 700;')
        self.t_visor.setStyleSheet(f'color: {css(c["texto"])}; font-size: 13px;')
        self.painel.estilo()
        for w in (self.lateral, self.barra, self.grade.viewport(), self.visor):
            w.update()

    def changeEvent(self, e):
        if e.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange) and not getattr(self, '_estilando', 0):
            self._estilando = 1
            self.estilo()
            self._estilando = 0
        super().changeEvent(e)

    # ---------- varredura
    def varrer_fundo(self):
        if self._varrendo:
            return
        self._varrendo = True
        self.lateral.status = 'Atualizando a biblioteca…'
        self.lateral.update()

        def trabalho():
            try:
                m, r = Biblioteca.varrer(self.bib, progresso=lambda a, b: self.sv.progresso.emit(a, b),
                                         cancelado=lambda: getattr(self, '_fechando', False))
            except Exception:
                m, r = 0, 0
            self.sv.fim.emit(m, r)
        threading.Thread(target=trabalho, daemon=True).start()

    def _progresso_varredura(self, a, b):
        self.lateral.status = f'Atualizando a biblioteca… {a} de {b}'
        self.lateral.update()
        if time.time() - self._ult_recarga > 3 and self.paginas.currentWidget() is self.grade:
            self._ult_recarga = time.time()
            self.recarregar()

    def _fim_varredura(self, mudados, removidos):
        self._varrendo = False
        self.lateral.status = ''
        self.lateral.update()
        if mudados or removidos:
            self.recarregar()
        self.limpar_apagadas()

    def recarregar(self):
        self.bib.carregar()
        if self.paginas.currentWidget() is self.grade:
            self.montar_grade(manter=True)

    def limpar_apagadas(self):
        """Como no macOS: depois de 30 dias em Recentemente Apagadas, o item vai para a Lixeira."""
        limite = time.time() - DIAS_APAGADAS * 86400
        velhas = [c for c, t in self.bib.apagadas.items() if t < limite]
        for c in velhas:
            self.mover_para_lixeira(c)
            if not os.path.exists(c):
                self.bib.esquecer(c)
        sumidas = [c for c in self.bib.apagadas if not os.path.exists(c)]
        for c in sumidas:
            self.bib.apagadas.pop(c, None)
        if velhas or sumidas:
            self.bib.gravar_estado()

    # ---------- seções e grade
    def mostrar_secao(self, chave):
        if self.visor.editando:
            self.cancelar_edicao()
        self.fechar_visor(mover=False)
        if chave.startswith('album:') and not self.bib.album(chave[6:]):
            chave = 'biblioteca'
        self.secao, self.extra = chave, None
        self.lateral.atual = chave
        self.lateral.update()
        if self.busca.text():
            self.busca.blockSignals(True)
            self.busca.clear()
            self.busca.blockSignals(False)
        self.montar_grade()

    def nome_secao(self, chave=None):
        chave = chave or self.secao
        nomes = {'biblioteca': 'Biblioteca', 'memorias': 'Memórias', 'favoritas': 'Favoritas',
                 'importacoes': 'Importações', 'videos': 'Vídeos', 'capturas': 'Capturas de Tela',
                 'apagadas': 'Recentemente Apagadas'}
        if chave.startswith('album:'):
            a = self.bib.album(chave[6:])
            return a['nome'] if a else ''
        return nomes.get(chave, '')

    def mudar_vista(self, v):
        self.vista = v
        self.seg.definir(self.VISTAS.index(v))
        if self.secao == 'biblioteca' and not self.busca.text():
            self.montar_grade()

    def montar_grade(self, manter=False):
        b, g = self.bib, self.grade
        q = self.busca.text().strip()
        pos = g.verticalScrollBar().value()
        no_fim = pos >= g.verticalScrollBar().maximum() - 2
        sel = {i.caminho for i in g.selecionados()} if manter else set()
        chave_modo = (self.secao, self.vista, q, self.extra and self.extra[0])
        manter = manter and getattr(self, '_ult_modo', None) == chave_modo
        self._ult_modo = chave_modo
        g.dias_restantes = None
        biblio = self.secao == 'biblioteca' and not q and not self.extra
        self.seg.setVisible(biblio)
        apag = self.secao == 'apagadas' and not q
        self.b_recuperar.setVisible(apag)
        self.b_apagar_def.setVisible(apag)
        self.b_voltar_lista.setVisible(bool(self.extra))
        self.t_secao.setText('' if biblio else (f'Buscar' if q else self.extra[0] if self.extra else self.nome_secao()))
        zoom = True
        if q:
            itens = buscar(b.visiveis(), q)
            g.set_fotos([(f'Resultados para “{q}”', contagem(itens), itens)], ao_fim=False,
                        vazio=('Nenhum Resultado', f'Nada corresponde a “{q}”. Busque por nome de arquivo ou data '
                                                    '(ex.: 2024, março 2024, 23/12/2024).'))
        elif self.extra:
            t, its = self.extra
            g.set_fotos([(t, contagem(its), its)], ao_fim=False)
        elif biblio:
            vis = b.visiveis()
            vazio = ('Nenhuma Foto', 'Coloque fotos na pasta Imagens ou use Arquivo ▸ Importar.')
            if self.vista in ('anos', 'meses'):
                zoom = False
                grupos = OrderedDict()
                for i in vis:
                    k = i.data.year if self.vista == 'anos' else (i.data.year, i.data.month)
                    grupos.setdefault(k, []).append(i)
                cartoes = []
                for k, its in grupos.items():
                    titulo = str(k) if self.vista == 'anos' else f'{MESES[k[1] - 1].capitalize()} de {k[0]}'
                    cartoes.append((titulo, contagem(its), its[len(its) // 2] if self.vista == 'anos' else its[-1],
                                    ('ano' if self.vista == 'anos' else 'mes', k, its)))
                g.set_cartoes(cartoes, 420 if self.vista == 'anos' else 300, vazio=vazio)
            elif self.vista == 'dias':
                grupos = OrderedDict()
                for i in vis:
                    grupos.setdefault(i.data.date(), []).append(i)
                g.set_fotos([(data_longa(d), f'{SEMANA[d.weekday()].capitalize()} · {contagem(its)}', its)
                             for d, its in grupos.items()], vazio=vazio)
            else:
                g.set_fotos([(None, None, vis)], flutuante=True, vazio=vazio)
        elif self.secao == 'memorias':
            zoom = False
            cartoes = [(t, s, its[len(its) // 2], ('lista', f'{t} — {s}' if t == 'Neste Dia' else t, its))
                       for t, s, its in b.memorias()]
            g.set_cartoes(cartoes, 340, ao_fim=False,
                          vazio=('Nenhuma Memória', 'As memórias aparecem quando há fotos de anos anteriores '
                                                    'nesta data ou meses com muitas fotos.'))
        else:
            itens = b.secao(self.secao)
            vazios = {'favoritas': ('Nenhuma Favorita', 'Toque em ♡ ou aperte . para marcar uma favorita.'),
                      'importacoes': ('Nenhuma Importação', 'Fotos novas e importadas aparecem aqui.'),
                      'videos': ('Nenhum Vídeo', ''), 'capturas': ('Nenhuma Captura de Tela', ''),
                      'apagadas': ('Nenhum Item Apagado', f'Os itens apagados ficam aqui por {DIAS_APAGADAS} dias '
                                                          'antes de irem para a Lixeira.')}
            vazio = vazios.get(self.secao, ('Álbum Vazio', 'Arraste fotos para o álbum na barra lateral ou use '
                                                           'o menu de contexto ▸ Adicionar ao Álbum.'))
            if self.secao == 'apagadas':
                g.dias_restantes = lambda i: max(0, DIAS_APAGADAS - int((time.time() - b.apagadas.get(i.caminho,
                                                                                                    time.time())) // 86400))
            g.set_fotos([(self.nome_secao(), contagem(itens), itens)], ao_fim=self.secao != 'apagadas', vazio=vazio)
        for w in (self.b_menos, self.zoom_s, self.b_mais):
            w.setVisible(zoom)
        if g.modo == 'fotos' and g.secoes and g.secoes[0][0]:
            self.t_secao.setText('')                # o título já está no topo da grade
        if manter:
            idx = [k for k, i in enumerate(g.lista) if i.caminho in sel]
            if idx:
                g.selecionar(idx)
            g.verticalScrollBar().setValue(g.verticalScrollBar().maximum() if no_fim else pos)

    def abrir_cartao(self, cartao):
        tipo, k, its = cartao[3]
        if tipo == 'ano':
            self.mudar_vista('meses')
            for n, c in enumerate(self.grade.cartoes):
                if c[3][1][0] == k:
                    self.grade.garantir_visivel(n)
                    self.grade.verticalScrollBar().setValue(int(self.grade.rect_celula(n).top() - 20))
                    break
        elif tipo == 'mes':
            self.mudar_vista('dias')
            for n, s in enumerate(self.grade.secoes):
                d = s[2][0].data
                if (d.year, d.month) == k:
                    self.grade.rolar_para_secao(n)
                    break
        else:
            self.extra = (k, its)
            self.montar_grade()

    def voltar_extra(self):
        if self.extra:
            self.extra = None
            self.montar_grade()

    def zoom(self, d):
        if self.paginas.currentWidget() is not self.grade or self.grade.modo != 'fotos':
            return
        self.grade.definir_tam(self.grade.tam * (1.25 if d > 0 else 0.8))
        self.sincronizar_zoom()

    def sincronizar_zoom(self):
        self.zoom_s.blockSignals(True)
        self.zoom_s.setValue(self.grade.tam)
        self.zoom_s.blockSignals(False)

    def alternar_lateral(self):
        self.lateral.setVisible(not self.lateral.isVisible())

    def selecionar_tudo(self):
        if self.paginas.currentWidget() is self.grade:
            self.grade.selecionar(range(len(self.grade.lista)))

    # ---------- alvo das ações
    def alvos(self):
        if self.paginas.currentWidget() is self.p_visor:
            return [self.visor.item] if self.visor.item else []
        return self.grade.selecionados()

    # ---------- visor
    def abrir_visor(self, idx):
        if not (0 <= idx < len(self.grade.lista)):
            return
        self.pos_visor = idx
        self.grade.selecionar([idx], idx)
        item = self.grade.lista[idx]
        self.visor.definir(item, self.bib.edicoes.get(item.caminho))
        self.paginas.setCurrentWidget(self.p_visor)
        self._modo_barra('visor')
        self._atualizar_barra_visor()
        self.visor.setFocus()

    def _atualizar_barra_visor(self):
        i = self.visor.item
        if not i:
            return
        self.t_visor.setText(f'<b>{data_longa(i.data)}</b>&nbsp;&nbsp;{i.data:%H:%M}')
        fav = i.caminho in self.bib.favoritas
        self.b_fav.nome = 'coracao-cheio' if fav else 'coracao'
        self.b_fav.update()
        self.b_girar.setEnabled(not i.video)
        self.b_editar.setEnabled(not i.video)

    def fechar_visor(self, mover=True):
        if self.paginas.currentWidget() is not self.p_visor:
            return
        if self.visor.editando:
            self.cancelar_edicao()
        self.paginas.setCurrentWidget(self.grade)
        self._modo_barra('grade')
        self.visor.info.hide()
        self.visor.definir(None, None)
        if mover and 0 <= self.pos_visor < len(self.grade.lista):
            self.grade.selecionar([self.pos_visor], self.pos_visor)
            self.grade.garantir_visivel(self.pos_visor)
        self.grade.setFocus()

    def navegar(self, d):
        n = self.pos_visor + d
        if 0 <= n < len(self.grade.lista):
            self.abrir_visor(n)

    def alternar_info(self):
        if self.paginas.currentWidget() is not self.p_visor:
            sel = self.grade.selecionados()
            if not sel:
                return
            self.abrir_visor(self.grade.lista.index(sel[-1]))
        inf = self.visor.info
        if inf.isVisible():
            inf.hide()
        else:
            inf.mostrar(self.visor.item, self.visor)
            inf.show()
            inf.raise_()
        self.b_info.marcado = inf.isVisible()
        self.b_info.update()

    # ---------- favoritas e rotação
    def favoritar(self, itens=None):
        itens = [i for i in (itens or self.alvos()) if i]
        if not itens:
            return
        todas = all(i.caminho in self.bib.favoritas for i in itens)
        for i in itens:
            (self.bib.favoritas.discard if todas else self.bib.favoritas.add)(i.caminho)
        self.bib.gravar_estado()
        if self.paginas.currentWidget() is self.p_visor:
            self._atualizar_barra_visor()
        elif self.secao == 'favoritas':
            self.montar_grade(manter=True)
        self.grade.viewport().update()

    def girar(self, graus=90, itens=None):
        if self.visor.editando:
            if self.visor.aba == 'cortar' and self.visor.corte:
                self.visor.ed['corte'] = self.visor.corte
            self.visor.ed = girar_edicao(self.visor.ed, graus)
            self.visor.corte = list(self.visor.ed.get('corte') or [0.0, 0.0, 1.0, 1.0])
            self.visor.ed.pop('corte', None) if self.visor.aba == 'cortar' else None
            self.visor.renderizar()
            return
        itens = [i for i in (itens or self.alvos()) if i and not i.video]
        for i in itens:
            ed = girar_edicao(self.bib.edicoes.get(i.caminho), graus)
            self._gravar_edicao(i, ed)
        if self.paginas.currentWidget() is self.p_visor and self.visor.item in itens:
            self.visor.ed = dict(self.bib.edicoes.get(self.visor.item.caminho, {}))
            self.visor.renderizar()
        self.grade.viewport().update()

    def _gravar_edicao(self, item, ed):
        if edicao_vazia(ed):
            self.bib.edicoes.pop(item.caminho, None)
        else:
            self.bib.edicoes[item.caminho] = {k: v for k, v in ed.items() if v}
        self.bib.gravar_estado()

    # ---------- edição
    def entrar_edicao(self):
        if self.paginas.currentWidget() is not self.p_visor:
            sel = self.grade.selecionados()
            if not sel:
                return
            self.abrir_visor(self.grade.lista.index(sel[-1]))
        v = self.visor
        if not v.item or v.item.video or v.editando:
            return
        self._ed_antes = dict(v.ed)
        v.editando = True
        v.info.hide()
        self._lateral_antes = self.lateral.isVisible()
        self.lateral.hide()
        self.painel.show()
        self._modo_barra('edicao')
        self.seg_ed.definir(0)
        self.mudar_aba('ajustar')
        self.painel.carregar()
        v.setFocus()

    def mudar_aba(self, aba):
        v = self.visor
        if v.aba == 'cortar' and aba != 'cortar' and v.corte:
            self._fixar_corte()
        v.aba = aba
        self.seg_ed.definir(['ajustar', 'filtros', 'cortar'].index(aba))
        self.painel.paginas.setCurrentIndex(['ajustar', 'filtros', 'cortar'].index(aba))
        if aba == 'cortar':
            v.corte = list(v.ed.get('corte') or [0.0, 0.0, 1.0, 1.0])
        elif aba == 'filtros':
            self.painel.filtros.definir(renderizar(v.reduzida(), {'girar': v.ed.get('girar', 0),
                                                                  'corte': v.ed.get('corte')}), v.ed.get('filtro'))
        v.renderizar()

    def _fixar_corte(self):
        v = self.visor
        c = [round(x, 5) for x in v.corte]
        if c[2] >= 0.999 and c[3] >= 0.999:
            v.ed.pop('corte', None)
        else:
            v.ed['corte'] = c
        v.corte = None

    def _sair_edicao(self):
        v = self.visor
        v.editando = False
        v.aba = 'ajustar'
        v.corte = None
        self.painel.hide()
        if getattr(self, '_lateral_antes', True):
            self.lateral.show()
        self._modo_barra('visor')
        v.renderizar()
        self._atualizar_barra_visor()
        v.setFocus()

    def concluir_edicao(self):
        v = self.visor
        if not v.editando:
            return
        if v.aba == 'cortar' and v.corte:
            self._fixar_corte()
        self._gravar_edicao(v.item, v.ed)
        v.ed = dict(self.bib.edicoes.get(v.item.caminho, {}))
        self._sair_edicao()
        self.grade.viewport().update()

    def cancelar_edicao(self):
        v = self.visor
        if not v.editando:
            return
        v.ed = dict(getattr(self, '_ed_antes', {}))
        self._sair_edicao()

    def reverter_edicao(self):
        """No modo Editar: volta ao original (Pronto confirma)."""
        v = self.visor
        v.ed = {}
        v.corte = [0.0, 0.0, 1.0, 1.0] if v.aba == 'cortar' else None
        self.painel.carregar()
        v.renderizar()

    def reverter_para_original(self, itens=None):
        if self.visor.editando:
            return self.reverter_edicao()
        for i in [i for i in (itens or self.alvos()) if i]:
            self._gravar_edicao(i, {})
        if self.paginas.currentWidget() is self.p_visor:
            self.visor.ed = {}
            self.visor.renderizar()
        self.grade.viewport().update()

    # ---------- apagar e recuperar
    def _perguntar(self, titulo, texto, botao):
        if os.environ.get('MACBOOK_FOTOS_SEM_PERGUNTA'):
            return True
        mb = QMessageBox(QMessageBox.Warning, titulo, texto, QMessageBox.Cancel, self)
        b = mb.addButton(botao, QMessageBox.DestructiveRole)
        mb.exec_()
        return mb.clickedButton() is b

    def apagar(self, itens=None):
        if self.secao == 'apagadas' and self.paginas.currentWidget() is self.grade:
            return self.apagar_definitivamente(itens)
        itens = [i for i in (itens or self.alvos()) if i]
        if not itens:
            return
        agora = time.time()
        for i in itens:
            self.bib.apagadas[i.caminho] = agora
        self.bib.gravar_estado()
        if self.paginas.currentWidget() is self.p_visor:
            pos = self.pos_visor
            self.montar_grade()
            if self.grade.lista:
                self.abrir_visor(min(pos, len(self.grade.lista) - 1))
            else:
                self.fechar_visor()
        else:
            self.montar_grade(manter=True)

    def recuperar(self, itens=None):
        itens = itens or self.grade.selecionados() or self.bib.secao('apagadas')
        for i in itens:
            self.bib.apagadas.pop(i.caminho, None)
        self.bib.gravar_estado()
        self.montar_grade(manter=True)

    def mover_para_lixeira(self, caminho):
        return subprocess.call(['kioclient5', 'move', caminho, 'trash:/'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)

    def apagar_definitivamente(self, itens=None):
        itens = [i for i in (itens or self.grade.selecionados() or self.bib.secao('apagadas'))
                 if i.caminho in self.bib.apagadas]
        if not itens:
            return 0
        n = len(itens)
        if not self._perguntar('Apagar Definitivamente', f'Mover {n} ite{"ns" if n > 1 else "m"} para a Lixeira? '
                               'Eles saem da biblioteca do Fotos.', 'Apagar'):
            return 0
        feitos = 0
        for i in itens:
            self.mover_para_lixeira(i.caminho)
            if not os.path.exists(i.caminho):
                self.bib.esquecer(i.caminho)
                feitos += 1
        if feitos < n:
            QMessageBox.warning(self, 'Fotos', 'Alguns itens não puderam ir para a Lixeira.') \
                if not os.environ.get('MACBOOK_FOTOS_SEM_PERGUNTA') else None
        self.montar_grade()
        return feitos

    # ---------- álbuns
    def novo_album(self, nome=None, itens=None):
        if nome is None:
            nome, ok = QInputDialog.getText(self, 'Novo Álbum', 'Nome do álbum:', text='Álbum sem Título')
            if not ok or not nome.strip():
                return None
        if itens is None:
            itens = self.alvos()
        ident = self.bib.criar_album(nome.strip(), [i.caminho for i in itens])
        self.lateral.definir(self.bib.albuns)
        self.mostrar_secao('album:' + ident)
        return ident

    def renomear_album(self, ident, nome=None):
        a = self.bib.album(ident)
        if not a:
            return
        if nome is None:
            nome, ok = QInputDialog.getText(self, 'Renomear Álbum', 'Nome do álbum:', text=a['nome'])
            if not ok:
                return
        self.bib.renomear_album(ident, nome)
        self.lateral.definir(self.bib.albuns)
        if self.secao == 'album:' + ident:
            self.montar_grade(manter=True)

    def apagar_album(self, ident):
        a = self.bib.album(ident)
        if not a or not self._perguntar('Apagar Álbum', f'Apagar o álbum “{a["nome"]}”? As fotos continuam na '
                                        'biblioteca.', 'Apagar'):
            return
        self.bib.apagar_album(ident)
        self.lateral.definir(self.bib.albuns)
        if self.secao == 'album:' + ident:
            self.mostrar_secao('biblioteca')

    def adicionar_ao_album(self, ident, caminhos):
        n = self.bib.adicionar_ao_album(ident, caminhos)
        if self.secao == 'album:' + ident:
            self.montar_grade(manter=True)
        return n

    def remover_do_album_atual(self):
        if not self.secao.startswith('album:') or self.paginas.currentWidget() is not self.grade:
            return
        self.bib.remover_do_album(self.secao[6:], [i.caminho for i in self.grade.selecionados()])
        self.montar_grade(manter=True)

    # ---------- menus de contexto
    def _menu_lateral(self, chave, pos):
        if not chave.startswith('album:'):
            return
        m = QMenu(self)
        m.addAction('Renomear Álbum…', lambda: self.renomear_album(chave[6:]))
        m.addAction('Apagar Álbum', lambda: self.apagar_album(chave[6:]))
        m.exec_(pos)

    def _menu_grade(self, pos):
        itens = self.grade.selecionados()
        if not itens:
            return
        m = QMenu(self)
        n = len(itens)
        if self.secao == 'apagadas' and not self.busca.text():
            m.addAction('Recuperar', lambda: self.recuperar(itens))
            m.addAction('Apagar Definitivamente…', lambda: self.apagar_definitivamente(itens))
            m.exec_(pos)
            return
        m.addAction('Abrir', lambda: self.abrir_visor(self.grade.atual))
        todas = all(i.caminho in self.bib.favoritas for i in itens)
        m.addAction('Remover das Favoritas' if todas else 'Marcar como Favorita', lambda: self.favoritar(itens))
        m.addAction('Girar no Sentido Horário', lambda: self.girar(90, itens))
        sub = m.addMenu('Adicionar ao Álbum')
        sub.addAction('Novo Álbum…', lambda: self.novo_album(itens=itens))
        if self.bib.albuns:
            sub.addSeparator()
        for a in self.bib.albuns:
            sub.addAction(a['nome'], lambda k=a['id']: self.adicionar_ao_album(k, [i.caminho for i in itens]))
        if self.secao.startswith('album:'):
            m.addAction('Remover do Álbum', self.remover_do_album_atual)
        if n == 1 and not itens[0].video:
            m.addAction('Usar como Plano de Fundo', lambda: self.usar_como_fundo(itens[0]))
        m.addSeparator()
        m.addAction('Exportar…', lambda: self.exportar(itens))
        m.addAction(marca.texto('Mostrar {no:finder}'), lambda: self.mostrar_no_finder(itens[-1]))
        if any(i.caminho in self.bib.edicoes for i in itens):
            m.addAction('Reverter para o Original', lambda: self.reverter_para_original(itens))
        m.addSeparator()
        m.addAction(f'Apagar {n} Ite{"ns" if n > 1 else "m"}' if n > 1 else 'Apagar Foto', lambda: self.apagar(itens))
        m.exec_(pos)

    # ---------- exportar, finder, importar
    def exportar(self, itens=None, destino=None):
        itens = [i for i in (itens or self.alvos()) if i]
        if not itens:
            return []
        if destino is None:
            if len(itens) == 1:
                base = os.path.splitext(itens[0].nome)[0] + ('.jpg' if not itens[0].video else
                                                             os.path.splitext(itens[0].nome)[1])
                destino, _ = QFileDialog.getSaveFileName(self, 'Exportar', os.path.join(pasta_imagens(), base))
            else:
                destino = QFileDialog.getExistingDirectory(self, f'Exportar {len(itens)} itens', pasta_imagens())
            if not destino:
                return []
        feitos = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for i in itens:
                if os.path.isdir(destino):
                    nome = os.path.splitext(i.nome)[0] + ('.jpg' if not i.video else os.path.splitext(i.nome)[1])
                    alvo = nome_livre(destino, nome)
                else:
                    alvo = destino
                if i.video:
                    shutil.copy2(i.caminho, alvo)
                    feitos.append(alvo)
                elif exportar_jpeg(i, self.bib.edicoes.get(i.caminho), alvo):
                    feitos.append(alvo)
        finally:
            QApplication.restoreOverrideCursor()
        return feitos

    def usar_como_fundo(self, item=None):
        """Plano de fundo da mesa (e da tela de bloqueio) pelo macbook-fundo. Foto editada: vale a versão editada,
        exportada uma vez para ~/.local/share/macbook-fotos/plano-de-fundo (o original não muda)."""
        item = item or (self.alvos() or [None])[-1]
        if not item or item.video or not shutil.which('macbook-fundo'):
            return None
        caminho = item.caminho
        if caminho in self.bib.edicoes:
            d = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'),
                             'macbook-fotos', 'plano-de-fundo')
            os.makedirs(d, exist_ok=True)
            for velho in os.listdir(d):                # só a última: não acumula cópias
                try:
                    os.remove(os.path.join(d, velho))
                except OSError:
                    pass
            feitos = self.exportar([item], d)
            if not feitos:
                return None
            caminho = feitos[0]
        subprocess.Popen(['macbook-fundo', 'aplicar', caminho], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return caminho

    def mostrar_no_finder(self, item=None):
        item = item or (self.alvos() or [None])[-1]
        if item and shutil.which('arquivos'):
            subprocess.Popen(['arquivos', os.path.dirname(item.caminho)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)

    def escolher_importar(self):
        d = DialogoImportar(self)
        if d.exec_() == QDialog.Accepted and d.escolha:
            self.importar_de(d.escolha)

    def importar_de(self, origem):
        destino = destino_importacao()
        os.makedirs(destino, exist_ok=True)
        if not os.environ.get('MACBOOK_FOTOS_PASTAS'):
            dentro = any(os.path.realpath(destino).startswith(os.path.realpath(p) + os.sep) or
                         os.path.realpath(destino) == os.path.realpath(p) for p in self.bib.pastas())
            if not dentro:
                self.bib.cfg['pastas'] = self.bib.pastas() + [destino]
                self.bib.gravar_cfg()
        prog = None
        if not os.environ.get('MACBOOK_FOTOS_SEM_PERGUNTA'):
            prog = QProgressDialog('Importando…', 'Parar', 0, 100, self)
            prog.setWindowTitle('Importar')
            prog.setMinimumDuration(300)

        def andamento(a, b):
            if prog:
                prog.setMaximum(max(1, b))
                prog.setValue(a)
                QApplication.processEvents()
                return not prog.wasCanceled()
        copiados, pulados = importar(origem, destino, [i.caminho for i in self.bib.itens], andamento)
        if prog:
            prog.close()
        if copiados:
            self.bib.varrer()
            self.bib.carregar()
        self.mostrar_secao('importacoes')
        self.lateral.status = f'{len(copiados)} importado(s), {pulados} duplicado(s) pulado(s)'
        self.lateral.update()
        QTimer.singleShot(6000, lambda: (setattr(self.lateral, 'status', '') if not self._varrendo else None,
                                         self.lateral.update()))
        return copiados, pulados

    def configurar_pastas(self):
        d = DialogoPastas(self, self.bib.cfg.get('pastas') or [pasta_imagens()], self.bib.cfg.get('incluir_mesa'))
        if d.exec_() == QDialog.Accepted:
            self.bib.cfg['pastas'] = d.pastas() or [pasta_imagens()]
            self.bib.cfg['incluir_mesa'] = d.mesa.isChecked()
            self.bib.gravar_cfg()
            self.varrer_fundo()

    def closeEvent(self, e):
        self._fechando = True
        self.car.cancelar()
        super().closeEvent(e)


def main():
    if '--version' in sys.argv:
        print(f'macbook-fotos {__version__}')
        return
    for k, v in (('XDG_CURRENT_DESKTOP', 'KDE'), ('KDE_FULL_SESSION', 'true'), ('KDE_SESSION_VERSION', '5')):
        os.environ.setdefault(k, v)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(QImageReader, 'setAllocationLimit'):
        QImageReader.setAllocationLimit(1024)
    app = QApplication(sys.argv)
    __import__('importlib.util').util.find_spec('macmenu') and __import__('macmenu').instalar(app)  # menu de texto do Mac
    app.setApplicationName('Fotos')
    app.setDesktopFileName('macbook-fotos')
    app.setWindowIcon(QIcon.fromTheme('shotwell', QIcon.fromTheme('photos')))
    from PyQt5.QtNetwork import QLocalServer, QLocalSocket
    servidor = f'macbook-fotos-{os.getuid()}'
    s = QLocalSocket()
    s.connectToServer(servidor)
    if s.waitForConnected(300):                # já aberto: só traz a janela para a frente
        s.write(b'mostrar')
        s.flush()
        s.waitForBytesWritten(300)
        return
    j = Fotos()
    QLocalServer.removeServer(servidor)
    srv = QLocalServer()
    srv.listen(servidor)

    def focar():
        j.showNormal() if j.isMinimized() else None
        j.show()
        j.raise_()
        j.activateWindow()
        if shutil.which('wmctrl'):
            QTimer.singleShot(250, lambda: subprocess.call(['wmctrl', '-ia', hex(int(j.winId()))],
                                                           stderr=subprocess.DEVNULL))

    def nova():
        con = srv.nextPendingConnection()
        con.readyRead.connect(lambda: (con.readAll(), focar()))
    srv.newConnection.connect(nova)
    focar()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
