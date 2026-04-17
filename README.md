# ChocoLary Doces e Presentes

Sistema local de pedidos para a ChocoLary, com duas experiências separadas:

- **cliente final**: acessa apenas **Cardápio** e **Pedidos**
- **responsável pela doceria**: acessa o painel **administrativo** com pedidos, cardápio e relatórios

## O que o sistema faz

### Área do cliente

- visualiza somente o cardápio e a tela de pedido
- escolhe combos no padrão da marca
- informa sabores, forma de recebimento e observações
- vê apenas os próprios pedidos recentes naquele navegador
- não consegue visualizar pedidos de outros clientes

### Área administrativa

- painel com resumo do dia
- cadastro e edição de produtos
- gestão de todos os pedidos
- atualização de status: novo, em preparo e entregue
- relatório diário com faturamento, ticket médio e itens mais vendidos
- exportação simples em CSV

## Padrão inicial do cardápio

- 25 docinhos = R$ 25,00
- 50 docinhos = R$ 45,00
- 100 docinhos = R$ 80,00

Sabores destacados no pedido:

- Brigadeiro
- Docinho de morango
- Beijinho de coco
- Beijinho tradicional
- Paçoquinha

## Tecnologias

- Python
- Flask
- SQLite
- HTML + CSS + JavaScript

## Como rodar

```bash
pip install -r requirements.txt
python app.py
```

Abra no navegador:

```text
http://127.0.0.1:5000
```

## Rotas principais

- `/cardapio` → área pública do cliente
- `/pedidos` → pedido público
- `/admin/login` → entrada do responsável da doceria
- `/admin` → painel administrativo

## PIN administrativo

Por padrão, o PIN é:

```text
1234
```

Para produção, altere via variável de ambiente:

```bash
DOCERIA_ADMIN_PIN=seu_pin
```

## Estrutura

- `app.py` — backend Flask e regras do sistema
- `schema.sql` — estrutura do banco
- `templates/` — páginas HTML públicas e administrativas
- `static/css/style.css` — visual responsivo
- `static/js/app.js` — cálculo automático e interação da tela de pedidos
- `instance/doceria.db` — banco SQLite local

## Observações

- o sistema cria o banco automaticamente na primeira execução
- a versão atual já vem pronta com o cardápio base da marca
- se você já tinha rodado uma versão anterior, o app aplica migração simples para os novos campos
# choco_lary
# choco_lary
