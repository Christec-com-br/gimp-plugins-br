#!/usr/bin/env python3
# Aumentar resolução — plugin para GIMP 3.
#
# Imagem > Aumentar resolução...
# Amplia a imagem 2, 3 ou 4 vezes. As camadas selecionadas são refeitas por um
# modelo de IA (Real-ESRGAN), que recria os detalhes em vez de só esticar os
# pixels. O resto da imagem (outras camadas, máscaras, seleção) é ampliado do
# jeito comum, para tudo continuar alinhado.
#
# O modelo roda fora do GIMP, na placa de vídeo (Vulkan), pelo programa oficial
# realesrgan-ncnn-vulkan, que fica em:
#     %USERPROFILE%\.gimp-aumentar-resolucao
#
# Licença: GPL v3 ou posterior.

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('GimpUi', '3.0')
gi.require_version('Gegl', '0.4')
from gi.repository import Gimp
from gi.repository import GimpUi
from gi.repository import Gegl
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import GObject

PROC = 'python-fu-aumentar-resolucao'
PASTA_MOTOR = os.path.join(os.path.expanduser('~'), '.gimp-aumentar-resolucao')
MOTOR = os.path.join(PASTA_MOTOR, 'realesrgan-ncnn-vulkan' + ('.exe' if os.name == 'nt' else ''))
MODELOS = {'foto': 'realesrgan-x4plus', 'desenho': 'realesrgan-x4plus-anime'}
FATOR_DA_IA = 4             # os dois modelos sempre ampliam 4 vezes
LIMITE_MP = 8.0             # maior camada que vai para a IA, em megapixels
TEMPO_MAXIMO = 1200         # segundos, por camada
PORCENTO = re.compile(r'(\d+)[.,](\d+)%')


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.EXECUTION_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def camadas_escolhidas(drawables):
    """As camadas que vão para a IA, ou None se a seleção tem algo que não serve."""
    camadas = []
    for item in drawables:
        if isinstance(item, Gimp.LayerMask):
            item = Gimp.Layer.from_mask(item)       # estava editando a máscara
        if (not isinstance(item, Gimp.Layer) or item.is_group()
                or isinstance(item, Gimp.TextLayer)):
            return None
        if item.get_id() not in [c.get_id() for c in camadas]:
            camadas.append(item)
    return camadas or None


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


def rodar_motor(entrada, saida, modelo, inicio_barra, tamanho_barra):
    """Roda a IA num processo separado. Devolve a mensagem de erro, ou None."""
    opcoes = {}
    if os.name == 'nt':
        opcoes['creationflags'] = 0x08000000    # sem abrir janela de console
    processo = subprocess.Popen(
        [MOTOR, '-i', entrada, '-o', saida, '-n', modelo, '-s', str(FATOR_DA_IA),
         '-m', os.path.join(PASTA_MOTOR, 'models')],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        cwd=PASTA_MOTOR, **opcoes)
    estado = {'feito': 0.0, 'linhas': []}

    def ler():
        # O programa escreve o andamento ("37,50%") e os avisos na saída de erro.
        for bruto in iter(processo.stderr.readline, b''):
            linha = bruto.decode('utf-8', 'replace').strip()
            achou = PORCENTO.fullmatch(linha)
            if achou:
                estado['feito'] = min(float(achou.group(1) + '.' + achou.group(2)) / 100.0, 1.0)
            elif linha:
                estado['linhas'].append(linha)

    leitor = threading.Thread(target=ler, daemon=True)
    leitor.start()
    inicio = time.time()
    while processo.poll() is None:
        Gimp.progress_update(inicio_barra + tamanho_barra * estado['feito'])
        time.sleep(0.15)
        if time.time() - inicio > TEMPO_MAXIMO:
            processo.kill()
            return 'A ampliação demorou demais e foi interrompida.'
    leitor.join(2)
    if processo.returncode != 0 or not os.path.exists(saida):
        detalhe = estado['linhas'][-1] if estado['linhas'] else 'código %s' % processo.returncode
        return ('A IA de ampliação não conseguiu rodar. Ela precisa de uma placa de vídeo com '
                'suporte a Vulkan e com o driver atualizado.\nDetalhe: ' + detalhe)
    return None


def trocar_pixels(image, camada, arquivo):
    """Põe na camada (já ampliada do jeito comum) os pixels feitos pela IA."""
    largura, altura = camada.get_width(), camada.get_height()
    nova = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, image, Gio.File.new_for_path(arquivo))
    image.insert_layer(nova, camada.get_parent(), image.get_item_position(camada))
    try:
        if nova.get_width() != largura or nova.get_height() != altura:
            nova.scale(largura, altura, False)
        area = Gegl.Rectangle.new(0, 0, largura, altura)
        destino = camada.get_shadow_buffer()
        nova.get_buffer().copy(area, Gegl.AbyssPolicy.NONE, destino, area)
        destino.flush()
        camada.merge_shadow(True)
        camada.update(0, 0, largura, altura)
    finally:
        image.remove_layer(nova)


def aumentar_resolucao(procedure, run_mode, image, drawables, config, data):
    camadas = camadas_escolhidas(drawables)
    if camadas is None:
        return erro(procedure, 'Selecione a camada da foto ou do desenho (pode ser mais de uma). '
                               'Grupos e camadas de texto não passam pela IA.')
    if not os.path.exists(MOTOR):
        return erro(procedure, 'O programa de IA (Real-ESRGAN) não foi encontrado em:\n' + MOTOR +
                               '\nEle é instalado à parte: veja o passo a mais da instalação.')
    for camada in camadas:
        if camada.get_lock_content():
            return erro(procedure, 'A camada "%s" está travada. Destrave os pixels dela antes '
                                   'de aumentar a resolução.' % camada.get_name())
        largura, altura = camada.get_width(), camada.get_height()
        if largura * altura > LIMITE_MP * 1e6:
            return erro(procedure, 'A camada "%s" tem %d × %d px e já é grande demais para a IA '
                                   '(o limite é de %d megapixels, algo como 3400 × 2300 px).'
                                   % (camada.get_name(), largura, altura, LIMITE_MP))

    if run_mode == Gimp.RunMode.INTERACTIVE:
        GimpUi.init(procedure.get_name())
        dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config)
        dialog.fill(['fator', 'tipo'])
        confirmou = dialog.run()
        dialog.destroy()
        if not confirmou:
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

    fator = int(config.get_property('fator')[1:])
    modelo = MODELOS[config.get_property('tipo')]

    Gegl.init(None)
    Gimp.progress_init('Processando… aumentando a resolução com IA')
    pasta = tempfile.mkdtemp(prefix='gimp-aumentar-resolucao-')
    try:
        # 1. A IA refaz cada camada escolhida, sempre em 4 vezes o tamanho original.
        prontas = []
        for i, camada in enumerate(camadas):
            entrada = os.path.join(pasta, 'entrada%d.png' % i)
            saida = os.path.join(pasta, 'saida%d.png' % i)
            exportar_camada(camada, entrada)
            falha = rodar_motor(entrada, saida, modelo,
                                0.9 * i / len(camadas), 0.9 / len(camadas))
            if falha:
                return erro(procedure, falha)
            prontas.append((camada, saida))

        # 2. A imagem inteira é ampliada do jeito comum e, nas camadas escolhidas,
        #    os pixels são trocados pelos da IA (reduzidos, se o fator pedido for menor).
        Gimp.progress_set_text('Processando… montando a imagem ampliada')
        Gimp.progress_update(0.92)
        image.undo_group_start()
        Gimp.context_push()
        try:
            Gimp.context_set_interpolation(Gimp.InterpolationType.CUBIC)
            image.scale(image.get_width() * fator, image.get_height() * fator)
            selecao_original = Gimp.Selection.save(image)
            Gimp.Selection.none(image)          # a troca de pixels obedece à seleção
            for camada, saida in prontas:
                trocar_pixels(image, camada, saida)
            image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
            image.remove_channel(selecao_original)
            image.set_selected_layers(camadas)
        finally:
            Gimp.context_pop()
            image.undo_group_end()
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class AumentarResolucao(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN,
                                            aumentar_resolucao, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                                       Gimp.ProcedureSensitivityMask.DRAWABLES)
        procedure.set_menu_label('Aumentar resolução...')
        procedure.set_documentation(
            'Amplia a imagem 2, 3 ou 4 vezes, recriando os detalhes com IA',
            'Amplia a imagem inteira. As camadas selecionadas são refeitas por um modelo de IA '
            '(Real-ESRGAN) que roda na placa de vídeo do próprio computador; o resto da imagem '
            'é ampliado do jeito comum.',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Image')

        fatores = Gimp.Choice.new()
        fatores.add('x2', 2, '2 vezes (o dobro)', '')
        fatores.add('x3', 3, '3 vezes', '')
        fatores.add('x4', 4, '4 vezes', '')
        procedure.add_choice_argument('fator', 'Aumentar', 'Quantas vezes a imagem aumenta',
                                      fatores, 'x2', GObject.ParamFlags.READWRITE)
        tipos = Gimp.Choice.new()
        tipos.add('foto', 0, 'Foto', '')
        tipos.add('desenho', 1, 'Desenho ou ilustração', '')
        procedure.add_choice_argument('tipo', 'Tipo de imagem', 'Escolhe o modelo de IA',
                                      tipos, 'foto', GObject.ParamFlags.READWRITE)
        return procedure


Gimp.main(AumentarResolucao.__gtype__, sys.argv)
