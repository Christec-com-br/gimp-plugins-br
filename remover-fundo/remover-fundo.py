#!/usr/bin/env python3
# Remover fundo — plugin para GIMP 3.
#
# Camada > Remover fundo
# Separa o assunto do fundo com um modelo de IA que roda no próprio computador
# (biblioteca rembg) e aplica o resultado como máscara de camada: o fundo some,
# mas nada é apagado, e a máscara pode ser corrigida à mão.
#
# O modelo roda fora do GIMP, num ambiente Python próprio:
#     %USERPROFILE%\.gimp-remover-fundo\venv
#
# Licença: GPL v3 ou posterior.

import os
import subprocess
import sys
import tempfile
import time

import gi
gi.require_version('Gimp', '3.0')
from gi.repository import Gimp
from gi.repository import Gio
from gi.repository import GLib

PROC = 'python-fu-remover-fundo'
MODELO = 'isnet-general-use'
PYTHON_MOTOR = os.path.join(os.path.expanduser('~'), '.gimp-remover-fundo', 'venv',
                            'Scripts', 'python.exe')
MOTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'motor.py')
TEMPO_MAXIMO = 600      # segundos (a primeira execução baixa o modelo)


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.EXECUTION_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def exportar_camada(camada, caminho):
    """Grava só a camada (sem máscara, sem as outras) num PNG."""
    w, h = camada.get_width(), camada.get_height()
    temp = Gimp.Image.new(w, h, Gimp.ImageBaseType.RGB)
    try:
        copia = Gimp.Layer.new_from_drawable(camada, temp)
        temp.insert_layer(copia, None, 0)
        copia.set_offsets(0, 0)
        if copia.get_mask() is not None:
            copia.remove_mask(Gimp.MaskApplyMode.DISCARD)
        Gimp.file_save(Gimp.RunMode.NONINTERACTIVE, temp, Gio.File.new_for_path(caminho), None)
    finally:
        temp.delete()


def rodar_motor(entrada, saida):
    """Roda o modelo num processo separado. Devolve a mensagem de erro, ou None."""
    ambiente = dict(os.environ)
    for variavel in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__'):
        ambiente.pop(variavel, None)            # não misturar com o Python do GIMP
    opcoes = {}
    if os.name == 'nt':
        opcoes['creationflags'] = 0x08000000    # sem abrir janela de console
    processo = subprocess.Popen([PYTHON_MOTOR, MOTOR, entrada, saida, MODELO],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, env=ambiente, **opcoes)
    inicio = time.time()
    while processo.poll() is None:
        Gimp.progress_pulse()
        time.sleep(0.15)
        if time.time() - inicio > TEMPO_MAXIMO:
            processo.kill()
            return 'O processamento demorou demais e foi interrompido.'
    saida_erro = processo.stderr.read().decode('utf-8', 'replace').strip()
    if processo.returncode != 0 or not os.path.exists(saida):
        ultima = saida_erro.splitlines()[-1] if saida_erro else 'erro desconhecido'
        return 'O modelo de remoção de fundo falhou: ' + ultima
    return None


def remover_fundo(procedure, run_mode, image, drawables, config, data):
    camada = drawables[0] if len(drawables) == 1 else None
    if not isinstance(camada, Gimp.Layer) or camada.is_group():
        return erro(procedure, 'Selecione uma única camada (que não seja um grupo).')
    if camada.get_mask() is not None:
        return erro(procedure, 'Esta camada já tem uma máscara. Aplique ou exclua a máscara '
                               'atual antes de remover o fundo de novo.')
    if not os.path.exists(PYTHON_MOTOR):
        return erro(procedure, 'O ambiente do modelo de IA não foi encontrado em:\n' + PYTHON_MOTOR)
    if not os.path.exists(MOTOR):
        return erro(procedure, 'O arquivo motor.py não está na pasta do plugin.')

    Gimp.progress_init('Processando… removendo o fundo')
    pasta = tempfile.mkdtemp(prefix='gimp-remover-fundo-')
    entrada = os.path.join(pasta, 'entrada.png')
    saida = os.path.join(pasta, 'saida.png')
    recorte_img = None
    try:
        exportar_camada(camada, entrada)
        falha = rodar_motor(entrada, saida)
        if falha:
            return erro(procedure, falha)

        recorte_img = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(saida))
        recorte = recorte_img.get_layers()[0]

        image.undo_group_start()
        try:
            selecao_original = Gimp.Selection.save(image)
            # O recorte entra como camada temporária só para a sua transparência virar seleção,
            # e a seleção vira a máscara da camada original.
            temp = Gimp.Layer.new_from_drawable(recorte, image)
            image.insert_layer(temp, camada.get_parent(), image.get_item_position(camada))
            _, ox, oy = camada.get_offsets()
            temp.set_offsets(ox, oy)
            image.select_item(Gimp.ChannelOps.REPLACE, temp)
            image.remove_layer(temp)

            if not camada.has_alpha():
                camada.add_alpha()              # para o fundo sair transparente ao aplicar/exportar
            mascara = camada.create_mask(Gimp.AddMaskType.SELECTION)
            camada.add_mask(mascara)

            image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
            image.remove_channel(selecao_original)
            image.set_selected_layers([camada])
        finally:
            image.undo_group_end()
    finally:
        if recorte_img is not None:
            recorte_img.delete()
        for arquivo in (entrada, saida):
            if os.path.exists(arquivo):
                os.remove(arquivo)
        try:
            os.rmdir(pasta)
        except OSError:
            pass
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class RemoverFundo(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, remover_fundo, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        procedure.set_menu_label('Remover fundo')
        procedure.set_documentation(
            'Remove o fundo da camada com IA, usando uma máscara de camada',
            'Separa o assunto do fundo com um modelo de IA que roda no próprio computador '
            'e aplica o resultado como máscara de camada, sem apagar nada.',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')
        return procedure


Gimp.main(RemoverFundo.__gtype__, sys.argv)
