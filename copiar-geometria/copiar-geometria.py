#!/usr/bin/env python3
# Copiar / colar tamanho e posição de camadas — plugin para GIMP 3.
#
# Camada > Copiar tamanho e posição  : guarda largura, altura e posição da camada selecionada.
# Camada > Colar tamanho e posição   : aplica esses valores às camadas selecionadas
#                                      (na mesma imagem ou em outra).
#
# Licença: GPL v3 ou posterior.

import json
import os
import sys

import gi
gi.require_version('Gimp', '3.0')
from gi.repository import Gimp
from gi.repository import GLib

PROC_COPIAR = 'python-fu-copiar-tamanho-posicao'
PROC_COLAR = 'python-fu-colar-tamanho-posicao'


def arquivo_dados():
    # Fica na pasta de perfil do GIMP, então vale entre imagens e entre sessões.
    return os.path.join(Gimp.directory(), 'copiar-geometria.json')


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.CALLING_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def copiar(procedure, run_mode, image, drawables, config, data):
    if len(drawables) != 1:
        return erro(procedure, 'Selecione uma única camada para copiar o tamanho e a posição.')

    origem = drawables[0]
    _, x, y = origem.get_offsets()
    dados = {
        'largura': origem.get_width(),
        'altura': origem.get_height(),
        'x': x,
        'y': y,
    }
    with open(arquivo_dados(), 'w', encoding='utf-8') as f:
        json.dump(dados, f)

    Gimp.message('Copiado: {largura} × {altura} px na posição ({x}, {y}).'.format(**dados))
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


def colar(procedure, run_mode, image, drawables, config, data):
    try:
        with open(arquivo_dados(), encoding='utf-8') as f:
            dados = json.load(f)
        largura, altura = int(dados['largura']), int(dados['altura'])
        x, y = int(dados['x']), int(dados['y'])
    except (OSError, ValueError, KeyError):
        return erro(procedure, 'Nada copiado ainda. Use antes "Camada > Copiar tamanho e posição".')

    camadas = [d for d in drawables if isinstance(d, Gimp.Layer)]
    if not camadas:
        return erro(procedure, 'Selecione ao menos uma camada para aplicar o tamanho e a posição.')

    image.undo_group_start()
    try:
        for camada in camadas:
            if camada.get_width() != largura or camada.get_height() != altura:
                camada.scale(largura, altura, False)
            camada.set_offsets(x, y)
    finally:
        image.undo_group_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class CopiarGeometria(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC_COPIAR, PROC_COLAR]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        if name == PROC_COPIAR:
            procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, copiar, None)
            procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
            procedure.set_menu_label('Copiar tamanho e posição')
            procedure.set_documentation(
                'Guarda o tamanho e a posição da camada selecionada',
                'Guarda largura, altura e posição da camada selecionada para aplicar '
                'em outra camada, na mesma imagem ou em outra.',
                name)
        else:
            procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, colar, None)
            procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                                           Gimp.ProcedureSensitivityMask.DRAWABLES)
            procedure.set_menu_label('Colar tamanho e posição')
            procedure.set_documentation(
                'Aplica o tamanho e a posição copiados às camadas selecionadas',
                'Redimensiona e move as camadas selecionadas para o tamanho e a posição '
                'guardados por "Copiar tamanho e posição".',
                name)

        procedure.set_image_types('*')
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')
        return procedure


Gimp.main(CopiarGeometria.__gtype__, sys.argv)
