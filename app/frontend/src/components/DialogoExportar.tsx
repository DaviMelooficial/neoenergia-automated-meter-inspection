import { Alert, Button, Checkbox, Group, Modal, SegmentedControl, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import { mensagemDeErro } from "../api/client";
import { exportacoes, type FiltroExportacao } from "../api/servicos";

interface Props {
  aberto: boolean;
  aoFechar: () => void;
  /** Exportar um lote; sem ele, por periodo (data da decisao). */
  lote?: string;
}

/**
 * Exportar as decisoes para devolver a Neoenergia: por lote ou por periodo, em CSV (Excel) ou
 * planilha. Uma linha por leitura decidida; com o lote, da para incluir as pendentes.
 */
export function DialogoExportar({ aberto, aoFechar, lote }: Props) {
  const [formato, setFormato] = useState<FiltroExportacao["formato"]>("xlsx");
  const [de, setDe] = useState("");
  const [ate, setAte] = useState("");
  const [incluirPendentes, setIncluirPendentes] = useState(false);
  const [baixando, setBaixando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const periodoInvalido = Boolean(de && ate && de > ate);

  const baixar = async () => {
    setErro(null);
    setBaixando(true);
    try {
      await exportacoes.decisoes({
        formato,
        lote,
        de: de || undefined,
        ate: ate || undefined,
        status: lote && incluirPendentes ? "todas" : "decididas",
      });
      aoFechar();
    } catch (e) {
      setErro(mensagemDeErro(e, "não foi possível gerar o arquivo"));
    } finally {
      setBaixando(false);
    }
  };

  return (
    <Modal opened={aberto} onClose={aoFechar} title={<Text fw={700}>Exportar decisões</Text>}>
      <Stack gap="sm">
        <Text size="sm">
          {lote ? (
            <>
              Lote <b>{lote}</b>: uma linha por leitura decidida.
            </>
          ) : (
            "Uma linha por leitura decidida no período (data da decisão)."
          )}
        </Text>
        <Group grow>
          <TextInput
            type="date"
            label={lote ? "Decididas a partir de (opcional)" : "De"}
            value={de}
            onChange={(e) => setDe(e.currentTarget.value)}
            data-testid="exportar-de"
          />
          <TextInput
            type="date"
            label={lote ? "Até (opcional)" : "Até"}
            value={ate}
            onChange={(e) => setAte(e.currentTarget.value)}
            error={periodoInvalido ? "fim antes do início" : undefined}
            data-testid="exportar-ate"
          />
        </Group>
        {lote && (
          <Checkbox
            label="Incluir as pendentes (com a decisão em branco)"
            checked={incluirPendentes}
            onChange={(e) => setIncluirPendentes(e.currentTarget.checked)}
          />
        )}
        <SegmentedControl
          value={formato}
          onChange={(v) => setFormato(v as FiltroExportacao["formato"])}
          data={[
            { value: "xlsx", label: "Planilha Excel" },
            { value: "csv", label: "CSV" },
          ]}
        />
        <Text size="xs" c="dimmed" data-testid="chave-devolucao">
          Cada linha é identificada por lote + linha do CSV + ID da foto (formato de devolução a
          confirmar com a Neoenergia).
        </Text>
        {erro && (
          <Alert color="red" role="alert">
            {erro}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={aoFechar}>
            Cancelar
          </Button>
          <Button
            onClick={() => void baixar()}
            loading={baixando}
            disabled={periodoInvalido || (!lote && !de && !ate)}
            data-testid="exportar-baixar"
          >
            Baixar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
