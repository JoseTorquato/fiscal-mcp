### Alterado

- **O espelho do Docker MCP Catalog aponta para a 0.3.2.**
  - **O que mudou:** nada muda para quem usa o pacote; a cópia versionada do
    `server.yaml` submetido ao catálogo do Docker passa a apontar para o commit
    da 0.3.2.
  - **Documento oficial:** não se aplica (metadado de distribuição, não fiscal).
  - **O que mudou no código:** `.docker-mcp-registry/servers/fiscal-mcp/server.yaml`,
    `commit` de `b1c5257` (v0.3.1) para `08c68ac` (v0.3.2); nenhuma outra
    linha muda. O mesmo `commit` vai para o docker/mcp-registry#4803.
  - **Desde quando vale:** não se aplica — próxima versão.
