import { Alert, Box, Button, Card, Center, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { EstrelaKorvian, LogoKorvian } from "../components/Marca";
import { CLIENTE } from "../config";

export function Login() {
  const { usuario, carregando, login } = useAuth();
  const navegar = useNavigate();
  const local = useLocation() as { state?: { de?: string } };
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  if (!carregando && usuario) {
    return <Navigate to={usuario.precisa_trocar_senha ? "/trocar-senha" : "/fila"} replace />;
  }

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setErro(null);
    setEnviando(true);
    try {
      const me = await login(email, senha);
      navegar(me.precisa_trocar_senha ? "/trocar-senha" : (local.state?.de ?? "/fila"), {
        replace: true,
      });
    } catch (err) {
      setErro(mensagemDeErro(err, "não foi possível entrar"));
    } finally {
      setEnviando(false);
    }
  };

  return (
    <Box
      mih="100vh"
      bg="var(--mantine-color-body)"
      style={{ position: "relative", overflow: "hidden" }}
    >
      {/* a estrela grande do pitch, no canto */}
      <Box
        aria-hidden="true"
        style={{ position: "absolute", right: -90, top: -90, color: "var(--mantine-color-text)", opacity: 0.95 }}
        visibleFrom="sm"
      >
        <EstrelaKorvian tamanho={360} />
      </Box>
      <Box p="xl" style={{ position: "relative" }}>
        <LogoKorvian tamanho={22} />
      </Box>
      <Center mih="calc(100vh - 160px)" p="md" style={{ position: "relative" }}>
        <Card className="k-card" withBorder shadow="lg" w={400} p="xl">
          <form onSubmit={enviar}>
            <Stack>
              <div>
                <Text className="k-kicker">{CLIENTE.nome}</Text>
                <Title order={2} className="k-titulo" mt={6}>
                  Inspeção de fotos de leitura
                </Title>
              </div>
              <TextInput
                label="E-mail"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.currentTarget.value)}
                required
                autoFocus
              />
              <PasswordInput
                label="Senha"
                autoComplete="current-password"
                value={senha}
                onChange={(e) => setSenha(e.currentTarget.value)}
                required
              />
              {erro && (
                <Alert color="red" data-testid="erro-login">
                  {erro}
                </Alert>
              )}
              <Button type="submit" loading={enviando} fullWidth size="md">
                Entrar
              </Button>
              <Text size="xs" c="dimmed" data-testid="aviso-lgpd">
                Tratamento de dados: este sistema registra quem acessa e as decisões tomadas,
                e guarda fotos e dados de medição só para a conferência das leituras da{" "}
                {CLIENTE.nome}, conforme a Lei Geral de Proteção de Dados (LGPD).
              </Text>
            </Stack>
          </form>
        </Card>
      </Center>
    </Box>
  );
}
