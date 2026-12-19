# Sala de Estudos

Player pessoal e enxuto para videoaulas hospedadas no Telegram. Ele lista seus cursos iniciados,
retoma cada aula do último ponto salvo e mostra somente os PDFs relacionados à aula atual.

## Executar

1. Instale as dependências: `pip install -r requirements.txt`.
2. Gere `aulas_cache.json` com o processo de sincronização do catálogo.
3. Configure `tg_config.json` localmente ou use `TG_API_ID`, `TG_API_HASH` e `TG_SESSION`.
4. Execute `python main.py`. Para hospedagem, defina `HOST=0.0.0.0` e `PORT`.

Não versionar `tg_config.json`, arquivos `.session`, `aulas_cache.json` nem `progresso.json`.
O servidor pode mostrar o catálogo sem Telegram; para reproduzir e transmitir PDFs, precisa de
uma sessão Telegram válida.

## Uso

- `/courses` lista cursos matriculados ou já iniciados. Use “Mostrar todos os cursos” para abrir
  outro curso do catálogo.
- `/courses/<id>` abre a aula salva mais recentemente ou a primeira aula do curso.
- `/courses/<id>/<message_id>` abre diretamente uma videoaula.
- O player salva a posição localmente e sincroniza com o servidor no máximo a cada minuto, além
  de salvar ao pausar, trocar de aula e sair da página. A conclusão do vídeo é automática depois
  de assistir pelo menos 90% do conteúdo.
- Os PDFs vinculados à aula podem ser visualizados na página, abertos em outra aba ou baixados.
  O navegador solicita o arquivo sob demanda e o servidor começa a transmitir antes de terminar
  o cache.
- Os controles do player são Video.js, servido localmente em `www/vendor/videojs/`; o app não
  carrega dependências de terceiros por CDN.

O streaming passa pelo servidor e consome a franquia de saída da hospedagem. O cache reduz
downloads repetidos do Telegram, não o tráfego enviado ao navegador.

## Dados e privacidade

O progresso de vídeo é salvo em `progresso.json`; cópias locais no navegador ajudam a retomar
mesmo quando a sincronização falha. O cache de PDFs fica em `.pdf_cache/` e pode ser apagado
sem remover o progresso. Em hospedagens com disco efêmero, faça backup de `progresso.json`.

Este app é de perfil único e não tem autenticação. Não o exponha como serviço público
multiusuário sem implementar autenticação, autorização e isolamento de dados.

## Projeto

- `server/`: Flask, catálogo, persistência de progresso e streaming Telegram.
- `www/`: interface simples do catálogo, player e PDFs relacionados.
- `.github/skills/studyplatform/SKILL.md`: instruções para outras IAs contribuírem sem expandir
  o escopo do produto.

## Testes

```bash
python -m unittest discover -s tests -v
python -m compileall -q server tests main.py
node --check www/player.js
git diff --check
```
