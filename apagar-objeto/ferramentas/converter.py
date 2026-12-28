# Converte o big-lama.pt (TorchScript) para ONNX com altura e largura livres.
#     python converter.py big-lama.pt lama_livre.onnx
# Precisa do PyTorch (testado com o 2.16, só de CPU) e do pacote onnx. O big-lama.pt é o
# LaMa (https://github.com/advimman/lama, licença Apache 2.0) em TorchScript, distribuído em
# https://github.com/Sanster/models/releases/tag/add_big_lama
# O exportador não conhece a transformada de Fourier nem números complexos, então estas
# cinco operações são ensinadas aqui. A transformada é escrita como multiplicação por
# matrizes de cossenos e senos montadas dentro do próprio modelo, a partir do tamanho da
# entrada: dá o mesmo resultado e é muito mais rápida no onnxruntime do que a operação DFT.
# Um complexo vira um tensor real com um eixo final de tamanho 2 (real, imaginário).
import math
import sys
import warnings

import torch

warnings.filterwarnings('ignore')

try:
    from torch.onnx._internal.torchscript_exporter import symbolic_helper as sh
    from torch.onnx._internal.torchscript_exporter.utils import register_custom_op_symbolic
except ImportError:                                  # versões mais antigas do PyTorch
    from torch.onnx import register_custom_op_symbolic, symbolic_helper as sh

OPSET = 17
FLOAT = 1                                            # código do float32 no ONNX


def inteiros(g, valores):
    return g.op('Constant', value_t=torch.tensor(valores, dtype=torch.int64))


def numero(g, valor):
    return g.op('Constant', value_t=torch.tensor(valor, dtype=torch.float32))


def contagem(g, quantos):
    """0, 1, 2 ... quantos-1, em inteiros."""
    return g.op('Range', inteiros(g, 0), quantos, inteiros(g, 1))


def ondas(g, linhas, colunas, periodo):
    """Cosseno e seno de 2*pi*i*j/periodo, em matrizes [linhas, colunas]."""
    i = g.op('Unsqueeze', contagem(g, linhas), inteiros(g, [1]))
    j = g.op('Unsqueeze', contagem(g, colunas), inteiros(g, [0]))
    resto = g.op('Mod', g.op('Mul', i, j), periodo)              # mantém o ângulo exato
    angulo = g.op('Mul', g.op('Div', g.op('Cast', resto, to_i=FLOAT),
                              g.op('Cast', periodo, to_i=FLOAT)), numero(g, 2.0 * math.pi))
    return g.op('Cos', angulo), g.op('Sin', angulo)


def raiz_da_area(g, altura, largura):
    return g.op('Sqrt', g.op('Cast', g.op('Mul', altura, largura), to_i=FLOAT))


def par(g, real, imaginario):
    eixo = inteiros(g, [-1])
    return g.op('Concat', g.op('Unsqueeze', real, eixo), g.op('Unsqueeze', imaginario, eixo),
                axis_i=-1)


def parte_real(g, z):
    return g.op('Gather', z, inteiros(g, 0), axis_i=-1)


def parte_imaginaria(g, z):
    return g.op('Gather', z, inteiros(g, 1), axis_i=-1)


def rfftn(g, x, s, dim, norm):
    """torch.fft.rfftn(x, dim=(-2, -1), norm='ortho') para x real [N, C, H, W]."""
    forma = g.op('Shape', x)
    altura = g.op('Gather', forma, inteiros(g, 2), axis_i=0)
    largura = g.op('Gather', forma, inteiros(g, 3), axis_i=0)
    metade = g.op('Add', g.op('Div', largura, inteiros(g, 2)), inteiros(g, 1))

    cos_l, sen_l = ondas(g, largura, metade, largura)            # [W, W/2+1]
    real = g.op('MatMul', x, cos_l)
    imag = g.op('Neg', g.op('MatMul', x, sen_l))

    cos_a, sen_a = ondas(g, altura, altura, altura)              # [H, H]
    real2 = g.op('Add', g.op('MatMul', cos_a, real), g.op('MatMul', sen_a, imag))
    imag2 = g.op('Sub', g.op('MatMul', cos_a, imag), g.op('MatMul', sen_a, real))

    escala = raiz_da_area(g, altura, largura)
    return par(g, g.op('Div', real2, escala), g.op('Div', imag2, escala))


def irfftn(g, z, s, dim, norm):
    """torch.fft.irfftn(z, s=(H, W), dim=(-2, -1), norm='ortho'); z é [N, C, H, W/2+1, 2]."""
    altura, largura = sh._unpack_list(s)
    real, imag = parte_real(g, z), parte_imaginaria(g, z)
    metade = g.op('Gather', g.op('Shape', real), inteiros(g, 3), axis_i=0)

    cos_a, sen_a = ondas(g, altura, altura, altura)
    real2 = g.op('Sub', g.op('MatMul', cos_a, real), g.op('MatMul', sen_a, imag))
    imag2 = g.op('Add', g.op('MatMul', cos_a, imag), g.op('MatMul', sen_a, real))

    # Só metade do espectro está guardada: as frequências do meio contam em dobro.
    k = contagem(g, metade)
    peso = g.op('Sub', numero(g, 2.0), g.op('Cast', g.op('Equal', k, inteiros(g, 0)), to_i=FLOAT))
    peso = g.op('Sub', peso, g.op('Cast', g.op('Equal', g.op('Mul', k, inteiros(g, 2)), largura),
                                  to_i=FLOAT))
    peso = g.op('Unsqueeze', peso, inteiros(g, [1]))
    cos_l, sen_l = ondas(g, metade, largura, largura)            # [W/2+1, W]
    saida = g.op('Sub', g.op('MatMul', real2, g.op('Mul', cos_l, peso)),
                 g.op('MatMul', imag2, g.op('Mul', sen_l, peso)))
    return g.op('Div', saida, raiz_da_area(g, altura, largura))


def main():
    origem, destino = sys.argv[1:3]
    rede = torch.jit._serialization.load(origem, map_location='cpu').eval()

    for nome, funcao in (('aten::fft_rfftn', rfftn), ('aten::fft_irfftn', irfftn),
                         ('aten::real', parte_real), ('aten::imag', parte_imaginaria),
                         ('aten::complex', par)):
        register_custom_op_symbolic(nome, funcao, OPSET)

    imagem = torch.rand(1, 3, 256, 320)
    mascara = (torch.rand(1, 1, 256, 320) > 0.7).float()
    eixos = {0: 'lote', 2: 'altura', 3: 'largura'}
    torch.onnx.export(rede, (imagem, mascara), destino, dynamo=False, opset_version=OPSET,
                      input_names=['image', 'mask'], output_names=['output'],
                      dynamic_axes={'image': eixos, 'mask': eixos, 'output': eixos})
    print('gravado', destino)


if __name__ == '__main__':
    main()
