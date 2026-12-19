# Videoaulas

Player pessoal para assistir aulas hospedadas no Telegram e retomar a reprodução no ponto salvo.
O app mantém apenas catálogo, player, progresso local e links para as mensagens do Telegram com as apostilas.

## Executar

1. Instale as dependências: `pip install -r requirements.txt`.
2. Opcionalmente, coloque um catálogo somente de leitura em `aulas_cache.json`.
3. Configure `TG_API_ID`, `TG_API_HASH` e `TG_SESSION` no ambiente ou use o `tg_config.json` existente.
4. Execute `python main.py`. Para hospedagem, defina `HOST=0.0.0.0` e `PORT`.

O servidor inicia mesmo sem arquivos JSON: sem catálogo, mostra uma biblioteca vazia; sem credenciais,
deixa a reprodução indisponível. O app não cria nem modifica arquivos JSON. Catálogo, configuração
legada e progresso de versões anteriores são apenas lidos. Se `progresso.json` existir, o navegador
importa seus dados uma vez para o armazenamento local; depois disso, o servidor não sincroniza progresso.
As credenciais podem ser fornecidas por variáveis de ambiente.

## Uso

- `/courses` mostra cursos matriculados e cursos iniciados neste navegador. “Ver todos os cursos”
  permite abrir os demais.
- `/courses/<id>` retoma a aula salva; `/courses/<id>/<message_id>` abre uma aula específica.
- O progresso fica no `localStorage` do navegador e não gera chamadas periódicas nem gravações no servidor.
- O vídeo é marcado como concluído automaticamente ao terminar após assistir pelo menos 90% dele.
- O Plyr 3.8.4 é servido localmente de `www/vendor/plyr/`, sem CDN.
- Apostilas abrem a mensagem correspondente em `t.me/c/...`; o servidor não baixa nem retransmite PDFs.
  O Telegram pode exigir que o aluno entre na conta e tenha acesso ao canal.
- "Abrir mensagem no Telegram" também permite assistir ao vídeo fora do player do site. Nesse caso,
  o streaming não passa pelo servidor desta aplicação, mas a posição não é acompanhada pelo player.

## Hospedagem e tráfego

O player do site ainda retransmite os vídeos do Telegram; essa saída nunca terá custo zero em uma
hospedagem remota. O link `t.me/c/...` é para a mensagem, não uma URL direta dos bytes do arquivo.
O Telegram não fornece uma URL pública e permanente para reproduzir mídias privadas diretamente
num elemento `<video>` sem autenticação. Para evitar o relay, abra a mensagem do vídeo no Telegram;
para manter o player e o tracking do site, use a reprodução incorporada. Para zerar o custo de
hospedagem do relay, execute `python main.py` no seu próprio computador.
O cache de vídeo é limitado a 32 MiB de RAM, conserva blocos recentes para voltar no vídeo e busca
no máximo 15 segundos adiante. Não há cache em disco para vídeos, nem tráfego de apostilas pelo servidor.

## Dados e privacidade

O progresso é específico deste navegador. Limpar os dados do site remove essa cópia; faça backup
antes de limpar o armazenamento local. O app não tem autenticação e é de perfil único, então não
publique o servidor de mídia como serviço multiusuário.

## Estrutura e testes

- `server/`: catálogo somente de leitura, associação simples de apostilas, rotas e streaming de vídeo Telegram.
- `www/`: biblioteca, player e estilos.
- `.github/skills/studyplatform/SKILL.md`: orientações para futuras alterações por agentes de IA.

```bash
python -m unittest discover -s tests -v
python -m compileall -q server tests main.py
node --check www/app.js
node --check www/player.js
git diff --check
```
