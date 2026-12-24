🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Fotos

A biblioteca de fotos por ano, mês e dia, com álbuns, favoritas, vídeos e edição que não altera o arquivo.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

![Fotos](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/fotos.webp)

## O que faz

- Lê a pasta Imagens sem copiar nada; a data vem do EXIF
- Biblioteca (Anos, Meses, Dias), Memórias, Favoritas, Importações, Vídeos, Capturas de Tela e Meus Álbuns
- Editar sem tocar no original: Luz, Cor, Preto e Branco, Filtros e Cortar, com Reverter; Exportar grava um JPEG novo
- Recentemente Apagadas por 30 dias; importar da câmera ou do pendrive sem duplicatas
- Rápida com milhares de fotos: só carrega as miniaturas visíveis

## Atalhos

| Atalho | O que faz |
|---|---|
| ⌘N | novo álbum |
| ⌘⇧I | importar |
| ⌘R | girar |
| ⌘I | informações |
| ⌘⌫ | apagar |
| ⌘F | buscar |

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

