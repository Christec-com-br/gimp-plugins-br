# gimp-plugins-br

Plugins em português para o GIMP 3. Cada plugin fica na sua própria pasta e pode ser
instalado sozinho.

Testados no GIMP 3.0.2 para Windows.

Tutoriais com passo a passo e prints: <https://gimpplugin.christec.com.br>

## Plugins

| Plugin | Onde aparece no GIMP | O que faz |
| --- | --- | --- |
| [Copiar tamanho e posição](copiar-geometria) | Camada > Copiar tamanho e posição / Colar tamanho e posição | Copia o tamanho e a posição de uma camada e aplica em outras. |
| [Criar forma](criar-forma) | Formas > Criar forma... / Refazer forma... | Desenha formas geométricas, setas, balões e linhas com bordas suaves, escolhidas por miniatura. |
| [Remover fundo](remover-fundo) | Camada > Remover fundo | Remove o fundo da camada com IA, rodando no próprio computador. |
| [Contorno e sombra](contorno-sombra) | Camada > Contorno e sombra... | Cria um contorno estilo adesivo e uma sombra suave em volta do que está na camada. |
| [Trocar fundo](trocar-fundo) | Camada > Trocar fundo... | Coloca uma cor, um degradê ou uma imagem como fundo novo atrás da camada. |
| [Desfocar fundo](desfocar-fundo) | Camada > Desfocar fundo... / Atualizar desfoque | Deixa o fundo desfocado e o assunto nítido, como no modo retrato. |
| [Apagar objeto](apagar-objeto) | Camada > Apagar objeto | Apaga o que estiver selecionado e refaz o fundo no lugar, com IA. |
| [Aumentar resolução](aumentar-resolucao) | Imagem > Aumentar resolução... | Amplia a imagem 2, 3 ou 4 vezes, recriando os detalhes com IA. |

## Como instalar um plugin

1. Baixe o arquivo `.zip` do plugin que você quer, na área **Releases** deste repositório.
2. No Windows, abra a pasta de plugins do GIMP:

   ```
   explorer "%APPDATA%\GIMP\3.0\plug-ins"
   ```

3. Abra o `.zip` e copie a pasta que está dentro dele para ali. O resultado tem de ser uma
   pasta com o nome do plugin e, dentro dela, o arquivo `.py` de mesmo nome. Exemplo:
   `plug-ins\criar-forma\criar-forma.py`.
4. Feche e abra o GIMP.

O **Remover fundo**, o **Apagar objeto** e o **Aumentar resolução** têm passos a mais,
descritos abaixo.

## Copiar tamanho e posição

1. Selecione a camada de origem e use **Camada > Copiar tamanho e posição**.
2. Selecione uma ou mais camadas de destino e use **Camada > Colar tamanho e posição**.

## Criar forma

![Formas disponíveis](docs/imagens/formas.png)

- **Formas > Criar forma...** abre uma grade de miniaturas com 45 formas: retângulos,
  elipse, triângulos, polígonos, estrelas, setas, coração, balões de fala e de pensamento,
  linhas e linhas com seta.
- A forma é desenhada numa camada nova, na área da seleção atual. Sem seleção, fica
  centralizada na imagem.
- Opções: largura e altura, preenchimento, cor, espessura e cor da borda, raio dos cantos.

![Janela do Criar forma](docs/imagens/janela-criar-forma.png)

**Formas > Refazer forma...** redesenha uma forma já criada em outro tamanho, sem
distorcer. Serve, por exemplo, para alongar uma seta sem esticar a ponta.

![Refazer forma](docs/imagens/refazer-forma.png)

## Remover fundo

**Camada > Remover fundo** separa o assunto do fundo e aplica o resultado como máscara de
camada. Nada é apagado: a máscara pode ser corrigida à mão ou excluída.

O modelo de IA roda fora do GIMP, num ambiente Python próprio, usando a biblioteca
[rembg](https://github.com/danielgatis/rembg). Além de copiar a pasta do plugin, é preciso
montar esse ambiente uma vez (testado com Python 3.12):

```
python -m venv "%USERPROFILE%\.gimp-remover-fundo\venv"
```

```
"%USERPROFILE%\.gimp-remover-fundo\venv\Scripts\pip.exe" install "rembg[cpu]"
```

Na primeira vez que o plugin é usado, o modelo (cerca de 170 MB) é baixado
automaticamente; por isso a primeira execução demora mais.

## Contorno e sombra

1. Selecione a camada já recortada (por exemplo, depois do Remover fundo).
2. Use **Camada > Contorno e sombra...** e escolha as opções:
   - contorno: espessura e cor;
   - sombra: deslocamento, suavidade, cor e opacidade.
3. O contorno e a sombra são criados em camadas próprias, embaixo da camada selecionada.

Rodar de novo na mesma camada substitui o contorno e a sombra anteriores.

## Trocar fundo

1. Selecione a camada com o assunto.
2. Use **Camada > Trocar fundo...** e escolha o fundo novo: cor única, degradê (duas cores
   e direção) ou imagem (um arquivo do computador).
3. O fundo novo é criado numa camada própria, embaixo da camada selecionada. A imagem
   escolhida cobre a tela inteira, centralizada e sem distorcer.

Se a camada ainda tem o fundo original, ele é removido antes; para isso o plugin
**Remover fundo** precisa estar instalado. Rodar de novo na mesma camada substitui o
fundo anterior.

## Desfocar fundo

1. Selecione a camada com a foto.
2. Use **Camada > Desfocar fundo...** e escolha a intensidade do desfoque.
3. O assunto continua nítido (separado por máscara de camada) e o fundo desfocado entra
   numa camada própria, embaixo.

Precisa do plugin **Remover fundo** instalado. Rodar de novo na mesma camada substitui o
desfoque anterior.

Se algo do fundo ficou nítido por engano (ou parte do assunto ficou desfocada):

1. Clique na máscara da camada (a miniatura preta e branca) e pinte com o pincel: preto
   onde deve desfocar, branco onde deve ficar nítido.
2. Use **Camada > Atualizar desfoque**. O fundo desfocado é refeito a partir da máscara
   corrigida, com a mesma intensidade de antes.

## Apagar objeto

1. Selecione a camada da foto e contorne o que quer apagar com qualquer ferramenta de
   seleção. A Seleção livre serve bem, e não precisa de capricho.
2. Use **Camada > Apagar objeto**. O objeto some e o fundo é refeito no lugar.

Funciona melhor com objetos pequenos e médios. Objeto muito grande sai mais suave que o
resto da foto, e fundo com texto ou muito detalhe pode ficar embaralhado.

A IA é o [LaMa](https://github.com/advimman/lama) (licença Apache 2.0). Ela roda no próprio
computador, sem placa de vídeo, no mesmo ambiente Python do **Remover fundo**: se ele ainda
não está instalado, rode os dois comandos da seção dele. O arquivo do modelo é baixado à
parte (Windows):

1. Baixe o arquivo [`lama_livre.onnx`](https://github.com/Christec-com-br/gimp-plugins-br/releases/download/modelo-lama-1/lama_livre.onnx)
   (cerca de 200 MB).
2. Crie a pasta abaixo e mova o arquivo para dentro dela:

   ```
   mkdir "%USERPROFILE%\.gimp-apagar-objeto"
   ```

O modelo foi convertido para ONNX a partir do `big-lama.pt` distribuído em
[Sanster/models](https://github.com/Sanster/models/releases/tag/add_big_lama), com o script
[`ferramentas/converter.py`](apagar-objeto/ferramentas/converter.py).

## Aumentar resolução

1. Selecione a camada da foto ou do desenho.
2. Use **Imagem > Aumentar resolução...** e escolha quanto aumentar (2, 3 ou 4 vezes) e o
   tipo de imagem (foto, ou desenho/ilustração).
3. A imagem inteira aumenta. A camada selecionada é refeita por IA, que recria os detalhes;
   as outras camadas, as máscaras e a seleção são ampliadas do jeito comum.

A IA é o [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN), que roda na placa de vídeo
do próprio computador e precisa de uma placa com suporte a Vulkan. Numa NVIDIA RTX 3050,
uma foto de 1248 × 832 px leva cerca de 16 segundos. Camadas com mais de 8 megapixels não
são aceitas.

O programa da IA é instalado à parte (Windows):

1. Baixe o arquivo `realesrgan-ncnn-vulkan-20220424-windows.zip` na
   [página de lançamentos do Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0).
2. Crie a pasta abaixo e descompacte o conteúdo do `.zip` dentro dela:

   ```
   mkdir "%USERPROFILE%\.gimp-aumentar-resolucao"
   ```

   O arquivo `realesrgan-ncnn-vulkan.exe` e a pasta `models` têm de ficar diretamente
   nessa pasta.

## Licença

GPL v3 ou posterior. Veja o arquivo [LICENSE](LICENSE).
