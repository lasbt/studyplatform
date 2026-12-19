# Videoaulas

Player pessoal para assistir aulas hospedadas no Telegram e retomar a reprodução no ponto salvo.
O app mantém apenas catálogo, player, progresso local e links diretos para apostilas relacionadas.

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
- Uma apostila relacionada abre em uma nova aba no visualizador PDF do navegador por `/document/<id>`.
  O arquivo é transmitido sob demanda e não é guardado em cache no servidor.

## Hospedagem e tráfego

O catálogo e a interface são leves, mas o servidor ainda retransmite o vídeo do Telegram para o
navegador; essa saída de vídeo nunca terá custo zero em uma hospedagem remota. Não existe uma URL
Telegram pública, permanente e segura para substituir esse relay de mídias privadas. Para zerar o
custo de hospedagem, execute `python main.py` no seu próprio computador e acesse a partir dele.
O cache de vídeo é limitado a 32 MiB de RAM, conserva blocos recentes para voltar no vídeo e busca
no máximo 15 segundos adiante. Não há cache em disco para vídeos ou apostilas.

## Dados e privacidade

O progresso é específico deste navegador. Limpar os dados do site remove essa cópia; faça backup
antes de limpar o armazenamento local. O app não tem autenticação e é de perfil único, então não
publique o servidor de mídia como serviço multiusuário.

## Estrutura e testes

- `server/`: catálogo somente de leitura, associação simples de apostilas, rotas e streaming Telegram.
- `www/`: biblioteca, player e estilos.
- `.github/skills/studyplatform/SKILL.md`: orientações para futuras alterações por agentes de IA.

```bash
python -m unittest discover -s tests -v
python -m compileall -q server tests main.py
node --check www/app.js
node --check www/player.js
git diff --check
```
