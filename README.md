# API de Estudos — TRT4 cargo 14 (Tecnologia da Informação)

Serve o conteúdo dos 21 JSONs de estudo por HTTP, com um formato pronto para
ser lido em voz alta por um chatbot com síntese de fala.

- **291 itens**, cada um com `o_que_e`, `explicacao`, `exemplo` e `explicacao_exemplo`
- **20 disciplinas**, do Anexo II do Edital nº 01/2026
- Prova em **31/01/2027**

---

## Como subir

```powershell
python -m pip install -r requirements.txt
```

```powershell
python -m uvicorn main:app --port 8000
```

Depois abra `http://127.0.0.1:8000/docs` — a documentação interativa, onde dá
para testar cada rota pelo navegador.

Os JSONs são procurados em `dados/`, dentro do repositório, e só depois na
pasta de trabalho `../trt4-topicos-json/trt4-json`. Para apontar para outro
lugar, defina `TRT4_JSON_DIR`.

---

## Rotas

| Método | Rota | Para quê |
|---|---|---|
| GET | `/` | Panorama: total de itens, progresso, lista de rotas |
| GET | `/topicos` | As 20 disciplinas, com percentual estudado |
| GET | `/topicos/{disciplina}` | Uma disciplina inteira |
| GET | `/topicos/{disciplina}/{subtopico}` | Um subtópico |
| GET | `/itens/{slug}` | **Um item** — o caminho que o chatbot mais usa |
| GET | `/buscar?q=crase` | Busca por termo, tolerante a erro de digitação |
| GET | `/proximo` | Próximo item a estudar, por prioridade |
| GET | `/aleatorio` | Um item ao acaso, para revisão |
| GET | `/estatisticas` | Progresso geral e por disciplina |
| PATCH | `/itens/{slug}` | Marca estudado, registra revisão e questões |
| POST | `/sincronizar` | Grava o progresso de volta nos JSONs do tracker |
| POST | `/recarregar` | Relê os JSONs do disco, sem reiniciar o servidor |

`{disciplina}` aceita o id completo (`13-arquitetura-da-pdpj-br`) ou só o
número (`13`). `{subtopico}` aceita o id completo ou só o número final (`2`).

---

## O parâmetro `formato=voz`

Este é o ponto central para o chatbot. Os campos foram escritos para serem
**lidos na tela**: usam crases, setas, `nº`, `art.`, abreviações e, nos tópicos
técnicos, blocos de código com quebras de linha. Um sintetizador de voz lê isso
muito mal — soletra símbolos e trava na pontuação de código.

Com `?formato=voz` a API devolve o texto já normalizado:

```
GET /itens/03-politica-de-sustentabilidade-no-poder-judiciario?formato=voz
```

```json
{
  "voz": {
    "texto": "Política de sustentabilidade no Poder Judiciário. A Resolução CNJ número 400, de 16 de junho de 2021, institui...",
    "partes": { "titulo": "...", "o_que_e": "...", "explicacao": "...", "exemplo": "...", "explicacao_exemplo": "..." },
    "exemplo_e_codigo": false,
    "duracao_estimada_s": 183
  }
}
```

O que a normalização faz:

| Na tela | Falado |
|---|---|
| `nº 400/2021` | número 400, de 2021 |
| `art. 6º` | artigo 6º |
| `§ 1º` | parágrafo 1º |
| `o artigo definido a(s)` | o artigo definido a |
| `(1) ... (2) ...` | primeiro, ... segundo, ... |
| `A → B` | A leva a B |
| `60%` | 60 por cento |
| `TCP/IP` | TCP IP |
| `2024-2026` | 2024 a 2026 |
| travessões, aspas curvas, markdown | pontuação simples |

**Código não é falado.** Quando o `exemplo` é código-fonte — detectado por
heurística, veja `eh_codigo()` em `voz.py` — ele é substituído por um aviso
curto, e a explicação do exemplo, que é prosa e se sustenta sozinha, segue
normalmente. O campo `exemplo_e_codigo` avisa o chatbot, que pode mostrar o
código na tela enquanto fala.

Use `formato=ambos` para receber o texto original **e** a versão falada —
útil quando a interface mostra e fala ao mesmo tempo.

---

## Busca tolerante a erro

Transcrição de voz erra muito, então a busca tem duas etapas. Primeiro procura
por substring, sem acento e sem diferenciar maiúsculas. Se não achar nada, cai
para semelhança de escrita (`difflib`), com limiar mais frouxo para palavras
curtas:

```
/buscar?q=kubernets     -> Kubernetes
/buscar?q=jenkis        -> Jenkins
/buscar?q=micro servicos-> Microsserviços distribuídos
/buscar?q=crasse        -> Emprego do sinal indicativo de crase
```

Um 404 em `/itens/{slug}` também devolve `sugestoes` com slugs parecidos.

---

## Progresso

Os JSONs de conteúdo **não são alterados** pelo uso normal da API. O progresso
fica em `progresso.json`, neste diretório — pequeno, fácil de apagar ou
versionar sem risco para os 700 KB de conteúdo.

```powershell
curl.exe -X PATCH http://127.0.0.1:8000/itens/13-docker -H "Content-Type: application/json" -d '{\"estudado\":true,\"questoes_resolvidas\":10,\"acertos\":8}'
```

`POST /sincronizar` grava esse progresso de volta nos JSONs originais,
preenchendo `estudado`, `status`, `revisoes`, `questoes_resolvidas` e `acertos`
e calculando o status de cada subtópico e disciplina. Nenhum campo de conteúdo
é tocado, e na primeira sincronização é criada uma cópia `.json.bak` de cada
arquivo alterado.

---

## Ligando ao chatbot de voz

O fluxo típico, com a IA no meio:

1. O usuário fala: *"me explica crase"*
2. O STT transcreve e o chatbot chama `GET /buscar?q=crase`
3. Pega o primeiro `slug` e chama `GET /itens/{slug}?formato=voz`
4. Manda `voz.texto` para o TTS — ou, para controlar o ritmo, fala
   `voz.partes` uma de cada vez, pausando entre elas
5. Ao fim, `PATCH /itens/{slug}` com `{"registrar_revisao": true}`

Para uma sessão guiada, troque o passo 2 por `GET /proximo`, que devolve o item
mais importante ainda não estudado — ordenando por peso da disciplina, depois
pela prioridade do JSON, depois pela ordem do edital.

`duracao_estimada_s` serve para o chatbot avisar antes de começar
(*"são uns três minutos, quer ouvir?"*), já que alguns itens passam de 2.000
caracteres.

---

## Arquivos

| Arquivo | O que faz |
|---|---|
| `main.py` | As rotas |
| `conteudo.py` | Carrega os JSONs e monta os índices de busca |
| `voz.py` | Normalização para síntese de fala |
| `progresso.py` | Progresso e sincronização de volta para os JSONs |
| `progresso.json` | Criado no primeiro PATCH (fora do git) |
| `dados/` | Os 21 JSONs, cópia que viaja no repositório |
| `Dockerfile`, `Procfile`, `render.yaml` | Deploy |

---

## Ressalva sobre o conteúdo

As disciplinas `03-nocoes-de-legislacao` e `18-normativos-pdpj-br-e-governanca-trt4`
foram escritas sem acesso aos textos oficiais dos normativos (o portal do CNJ
recusa acesso automatizado). Os itens trazem avisos **"ATENÇÃO METODOLÓGICA"**
marcando o que precisa ser conferido no ato oficial — tipicamente numeração de
artigos e redação literal. O sentido e o contexto de cada norma foram
verificados em mais de uma fonte.

---

## Hospedagem

O repositório já vem pronto para subir. Três arquivos cobrem os serviços mais
comuns — use o que o seu pedir:

| Arquivo | Serve para |
|---|---|
| `render.yaml` | Render (Blueprint) |
| `Procfile` | Railway, Heroku e compatíveis |
| `Dockerfile` | Fly.io, Hugging Face Spaces, Google Cloud Run |

O comando de início, se o serviço pedir à mão:

```
uvicorn main:app --host 0.0.0.0 --port $PORT
```

### Três coisas para saber antes de subir

**1. Defina `API_CHAVE`.** Sem ela, `PATCH /itens/{slug}`, `POST /sincronizar`
e `POST /recarregar` só respondem a chamadas da própria máquina — hospedado,
tudo que escreve devolve **403**. Com a chave definida nas variáveis de
ambiente do serviço, essas rotas passam a exigir o cabeçalho:

```
X-API-Key: sua-chave-aqui
```

As rotas de leitura continuam abertas, que é o que o chatbot precisa. Gere uma
chave com:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Nunca versione a chave: ela vai nas variáveis de ambiente do serviço, e o
`.env` está no `.gitignore`.

**2. O progresso se perde.** Em plano gratuito o disco costuma ser efêmero:
`progresso.json` desaparece a cada reinício ou novo deploy. Para estudo isso
pode até bastar, se o chatbot for só ler conteúdo. Se quiser guardar progresso
de verdade, há dois caminhos: apontar `PROGRESSO_ARQUIVO` para um volume
persistente, quando o serviço oferecer um, ou trocar o `progresso.py` por um
banco — Postgres gratuito do Neon ou do Supabase resolve.

**3. O serviço dorme.** Os planos gratuitos suspendem a aplicação depois de uns
15 minutos sem acesso, e a primeira chamada seguinte demora de 30 a 60 segundos
para responder. Vale o chatbot tratar esse primeiro tempo de espera, ou fazer
uma chamada a `GET /` para acordar o serviço antes de começar a conversa.

### `POST /sincronizar` hospedado

Essa rota grava nos JSONs de `dados/`, que no servidor são efêmeros — o que
ela escrever lá some no próximo deploy, e o repositório não é alterado. Ela faz
sentido rodando **localmente**, onde atualiza o seu tracker de verdade. Use a
API hospedada para ler e estudar, e sincronize na sua máquina.
