#!/usr/bin/env python3
# Apagar objeto — plugin para GIMP 3.
#
# Camada > Apagar objeto
# Apaga o que estiver selecionado e refaz o fundo no lugar, com um modelo de IA (LaMa)
# que roda no próprio computador. Basta contornar o objeto com qualquer ferramenta de
# seleção, sem precisar de capricho.
#
# O modelo roda fora do GIMP, no mesmo ambiente Python do plugin Remover fundo:
#     %USERPROFILE%\.gimp-remover-fundo\venv
# e o arquivo do modelo fica em:
#     %USERPROFILE%\.gimp-apagar-objeto\lama_livre.onnx
#
# Licença: GPL v3 ou posterior.

import os
import shutil
import subprocess
import sys
import tempfile
import time

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('Gegl', '0.4')
from gi.repository import Gegl
from gi.repository import Gimp
from gi.repository import Gio
from gi.repository import GLib

PROC = 'python-fu-apagar-objeto'
PYTHON_MOTOR = os.path.join(os.path.expanduser('~'), '.gimp-remover-fundo', 'venv',
                            'Scripts', 'python.exe')
MODELO = os.path.join(os.path.expanduser('~'), '.gimp-apagar-objeto', 'lama_livre.onnx')
MOTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'motor.py')
TEMPO_MAXIMO = 600      # segundos
LADO_DA_IA = 512        # a janela do motor tem pelo menos este lado, ou o dobro do objeto
FOLGA = 64              # o quanto o motor pode crescer a área marcada (FOLGA_MAXIMA dele)


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.EXECUTION_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def trecho_para_a_ia(camada, sel):
    """Retângulo da camada (x, y, largura, altura) que vai para a IA: a parte selecionada
    mais o entorno que o motor usa para refazer o fundo. Imagem grande não vai inteira."""
    x1, y1, x2, y2 = sel
    maior = max(x2 - x1, y2 - y1) + 2 * FOLGA
    margem = max(LADO_DA_IA, 2 * maior) + 8      # cabe a janela do motor, mesmo junto da borda
    x = max(x1 - margem, 0)
    y = max(y1 - margem, 0)
    return (x, y, min(x2 + margem, camada.get_width()) - x,
            min(y2 + margem, camada.get_height()) - y)


def gravar_png(origem, largura, altura, dx, dy, caminho, achatar):
    """Grava num PNG o trecho de `origem` que começa em (dx, dy) e tem largura × altura."""
    temp = Gimp.Image.new(largura, altura, Gimp.ImageBaseType.RGB)
    try:
        copia = Gimp.Layer.new_from_drawable(origem, temp)
        temp.insert_layer(copia, None, 0)
        copia.set_offsets(-dx, -dy)
        copia.set_visible(True)                 # a cópia herda o estado da origem, e o PNG
        copia.set_opacity(100.0)                # sai com o que se vê: tem de ser a cópia pura
        copia.set_mode(Gimp.LayerMode.NORMAL)
        if copia.get_mask() is not None:
            copia.remove_mask(Gimp.MaskApplyMode.DISCARD)
        if achatar:
            temp.flatten()                      # o que ficou de fora vira a cor de fundo
        else:
            copia.resize_to_image_size()
        # Arquivo de passagem: compressão mínima, que grava muitas vezes mais rápido.
        exportar = Gimp.get_pdb().lookup_procedure('file-png-export')
        opcoes = exportar.create_config()
        opcoes.set_property('run-mode', Gimp.RunMode.NONINTERACTIVE)
        opcoes.set_property('image', temp)
        opcoes.set_property('file', Gio.File.new_for_path(caminho))
        opcoes.set_property('compression', 1)
        opcoes.set_property('save-transparent', True)
        exportar.run(opcoes)
    finally:
        temp.delete()


def rodar_motor(entrada, mascara, saida):
    """Roda o modelo num processo separado. Devolve (erro, retângulo que mudou)."""
    ambiente = dict(os.environ)
    for variavel in ('PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__'):
        ambiente.pop(variavel, None)            # não misturar com o Python do GIMP
    opcoes = {}
    if os.name == 'nt':
        opcoes['creationflags'] = 0x08000000    # sem abrir janela de console
    registro = saida + '.txt'
    with open(registro, 'wb') as resposta:
        processo = subprocess.Popen([PYTHON_MOTOR, MOTOR, entrada, mascara, saida, MODELO],
                                    stdout=resposta, stderr=subprocess.PIPE,
                                    stdin=subprocess.DEVNULL, env=ambiente, **opcoes)
        inicio = time.time()
        while processo.poll() is None:
            Gimp.progress_pulse()
            time.sleep(0.15)
            if time.time() - inicio > TEMPO_MAXIMO:
                processo.kill()
                return 'O processamento demorou demais e foi interrompido.', None
        saida_erro = processo.stderr.read().decode('utf-8', 'replace').strip()
    if processo.returncode != 0 or not os.path.exists(saida):
        ultima = saida_erro.splitlines()[-1] if saida_erro else 'erro desconhecido'
        if ultima.startswith('AVISO: '):          # recado do motor para quem está usando
            return ultima[len('AVISO: '):], None
        return 'O modelo de IA falhou: ' + ultima, None
    with open(registro, 'r') as resposta:
        numeros = resposta.read().split()
    if len(numeros) != 4:
        return 'O modelo de IA não informou o trecho alterado.', None
    return None, [int(n) for n in numeros]


def trocar_pixels(image, camada, arquivo, trecho, mudou):
    """Põe na camada os pixels refeitos pela IA, só no retângulo que mudou."""
    x0, y0, x1, y1 = mudou
    nova = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, image, Gio.File.new_for_path(arquivo))
    image.insert_layer(nova, camada.get_parent(), image.get_item_position(camada))
    try:
        tudo = Gegl.Rectangle.new(0, 0, camada.get_width(), camada.get_height())
        de = Gegl.Rectangle.new(x0, y0, x1 - x0, y1 - y0)
        para = Gegl.Rectangle.new(trecho[0] + x0, trecho[1] + y0, x1 - x0, y1 - y0)
        destino = camada.get_shadow_buffer()
        camada.get_buffer().copy(tudo, Gegl.AbyssPolicy.NONE, destino, tudo)
        nova.get_buffer().copy(de, Gegl.AbyssPolicy.NONE, destino, para)
        destino.flush()
        camada.merge_shadow(True)
        camada.update(para.x, para.y, para.width, para.height)
    finally:
        image.remove_layer(nova)


def apagar_objeto(procedure, run_mode, image, drawables, config, data):
    camada = drawables[0] if len(drawables) == 1 else None
    if isinstance(camada, Gimp.LayerMask):
        camada = Gimp.Layer.from_mask(camada)       # estava editando a máscara
    if (not isinstance(camada, Gimp.Layer) or camada.is_group()
            or isinstance(camada, Gimp.TextLayer)):
        return erro(procedure, 'Selecione uma única camada (que não seja um grupo nem um texto).')
    if camada.get_lock_content():
        return erro(procedure, 'Esta camada está travada. Destrave os pixels dela antes de '
                               'apagar um objeto.')

    _, tem_selecao, sx1, sy1, sx2, sy2 = Gimp.Selection.bounds(image)
    if not tem_selecao:
        return erro(procedure, 'Selecione primeiro o que quer apagar (com a Seleção livre, por '
                               'exemplo) e chame o comando de novo.')
    _, ox, oy = camada.get_offsets()
    sel = (max(sx1 - ox, 0), max(sy1 - oy, 0),
           min(sx2 - ox, camada.get_width()), min(sy2 - oy, camada.get_height()))
    if sel[0] >= sel[2] or sel[1] >= sel[3]:
        return erro(procedure, 'A seleção não pega nenhuma parte desta camada.')

    if not os.path.exists(PYTHON_MOTOR):
        return erro(procedure, 'O ambiente do modelo de IA não foi encontrado em:\n' + PYTHON_MOTOR +
                               '\nEle é o mesmo do plugin Remover fundo.')
    if not os.path.exists(MODELO):
        return erro(procedure, 'O arquivo do modelo de IA não foi encontrado em:\n' + MODELO +
                               '\nEle é baixado à parte: veja o passo a mais da instalação.')
    if not os.path.exists(MOTOR):
        return erro(procedure, 'O arquivo motor.py não está na pasta do plugin.')

    Gegl.init(None)
    Gimp.progress_init('Processando… apagando o objeto')
    pasta = tempfile.mkdtemp(prefix='gimp-apagar-objeto-')
    entrada = os.path.join(pasta, 'entrada.png')
    mascara = os.path.join(pasta, 'mascara.png')
    saida = os.path.join(pasta, 'saida.png')
    trecho = trecho_para_a_ia(camada, sel)
    try:
        image.undo_group_start()
        Gimp.context_push()
        try:
            preto = Gegl.Color.new('black')
            Gimp.context_set_background(preto)
            selecao = Gimp.Selection.save(image)
            gravar_png(camada, trecho[2], trecho[3], trecho[0], trecho[1], entrada, False)
            gravar_png(selecao, trecho[2], trecho[3], ox + trecho[0], oy + trecho[1], mascara, True)

            falha, mudou = rodar_motor(entrada, mascara, saida)
            if falha:
                image.remove_channel(selecao)
                return erro(procedure, falha)

            Gimp.Selection.none(image)              # a troca de pixels obedece à seleção
            trocar_pixels(image, camada, saida, trecho, mudou)
            image.select_item(Gimp.ChannelOps.REPLACE, selecao)
            image.remove_channel(selecao)
            image.set_selected_layers([camada])
        finally:
            Gimp.context_pop()
            image.undo_group_end()
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class ApagarObjeto(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, apagar_objeto, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        procedure.set_menu_label('Apagar objeto')
        procedure.set_documentation(
            'Apaga o que está selecionado e refaz o fundo no lugar, com IA',
            'Apaga da camada o que estiver dentro da seleção e refaz o fundo no lugar com um '
            'modelo de IA (LaMa) que roda no próprio computador.',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')
        return procedure


Gimp.main(ApagarObjeto.__gtype__, sys.argv)
