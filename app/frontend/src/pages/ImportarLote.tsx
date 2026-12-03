import { Alert, Anchor, Button, Card, Group, Progress, Stack, Text, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type DragEvent } from "react";
import { Link } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import { operacao, type UploadLoteOut } from "../api/servicos";
import { EstrelaKorvian } from "../components/Marca";
import { MB, numero, validarArquivo } from "../components/lotes";

type Estado =
  | { tipo: "escolher" }
  | { tipo: "enviando"; fracao: number }
  | { tipo: "pronto"; r: UploadLoteOut }
  | { tipo: "erro"; mensagem: string };

/**
 * Supervisor e admin: envia o ZIP da pasta de um lote (o CSV e as fotos). Mostra o progresso do
 * envio; o processamento continua no servidor e e acompanhado na tela do lote.
 */
export function ImportarLote() {
  const qc = useQueryClient();
  const entrada = useRef<HTMLInputElement>(null);
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [estado, setEstado] = useState<Estado>({ tipo: "escolher" });
  const [arrastando, setArrastando] = useState(false);

  const escolher = (f: File | undefined) => {
    if (!f) return;
    setEstado({ tipo: "escolher" });
    setArquivo(f);
    setAviso(validarArquivo(f));
  };

  const soltar = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setArrastando(false);
    escolher(e.dataTransfer.files?.[0]);
  };

  const enviar = async () => {
    if (!arquivo || aviso) return;
    setEstado({ tipo: "enviando", fracao: 0 });
    try {
      const r = await operacao.importarLote(arquivo, (fracao) => setEstado({ tipo: "enviando", fracao }));
      setEstado({ tipo: "pronto", r });
      setArquivo(null);
      void qc.invalidateQueries({ queryKey: ["lotes"] });
    } catch (e) {
      setEstado({ tipo: "erro", mensagem: mensagemDeErro(e, "não foi possível importar o lote") });
    }
  };

  const enviando = estado.tipo === "enviando";

  return (
    <Stack maw={720}>
      <Anchor component={Link} to="/lotes" size="sm">
        ← Lotes
      </Anchor>
      <Title order={2} className="k-titulo">
        Importar lote
      </Title>
      <Text size="sm" c="dimmed">
        Compacte a pasta do lote (o CSV e as fotos) num arquivo ZIP com o nome do lote e envie aqui.
      </Text>

      <Card
        withBorder
        p="xl"
        className="k-card"
        onDragOver={(e) => {
          e.preventDefault();
          setArrastando(true);
        }}
        onDragLeave={() => setArrastando(false)}
        onDrop={soltar}
        data-testid="area-soltar"
        style={{
          borderStyle: "dashed",
          borderColor: arrastando ? "var(--k-laranja)" : undefined,
          textAlign: "center",
        }}
      >
        <Stack align="center" gap="xs">
          <EstrelaKorvian tamanho={28} cor="var(--k-acento)" />
          <Text fw={600}>Arraste o ZIP do lote para cá</Text>
          <Button variant="default" onClick={() => entrada.current?.click()} disabled={enviando}>
            Escolher arquivo
          </Button>
          <input
            ref={entrada}
            type="file"
            accept=".zip,application/zip"
            hidden
            data-testid="entrada-arquivo"
            onChange={(e) => {
              escolher(e.currentTarget.files?.[0]);
              e.currentTarget.value = "";
            }}
          />
          {arquivo && (
            <Text size="sm" data-testid="arquivo-escolhido">
              {arquivo.name} ({(arquivo.size / MB).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB)
            </Text>
          )}
        </Stack>
      </Card>

      {aviso && (
        <Alert color="yellow" role="alert" data-testid="aviso-nome">
          {aviso}
        </Alert>
      )}

      {enviando && (
        <Stack gap={4} data-testid="progresso-envio">
          <Text size="sm">
            {estado.fracao < 1
              ? `Enviando… ${Math.round(estado.fracao * 100)}%`
              : "Arquivo enviado. Conferindo o conteúdo…"}
          </Text>
          <Progress value={estado.fracao * 100} animated aria-label="progresso do envio" />
        </Stack>
      )}

      <Group>
        <Button onClick={() => void enviar()} disabled={!arquivo || Boolean(aviso) || enviando} loading={enviando} data-testid="importar">
          Importar
        </Button>
      </Group>

      {estado.tipo === "erro" && (
        <Alert color="red" role="alert" title="O lote não foi importado" data-testid="erro-importacao">
          {estado.mensagem}
        </Alert>
      )}
      {estado.tipo === "pronto" && (
        <Alert color="green" title="Lote recebido" data-testid="resultado-importacao">
          <Stack gap={6}>
            <Text size="sm">
              {estado.r.lote}: {numero(estado.r.leituras)} leituras e {numero(estado.r.fotos)} fotos. O
              processamento continua no servidor.
            </Text>
            <Anchor component={Link} to={`/lotes/${estado.r.lote_id}`} size="sm">
              Acompanhar o lote
            </Anchor>
          </Stack>
        </Alert>
      )}
    </Stack>
  );
}
