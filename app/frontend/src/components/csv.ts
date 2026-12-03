/**
 * CSV gerado na tela (tabelas do painel), no padrao das exportacoes da API: `;`, UTF-8 com
 * BOM (o Excel em pt-BR abre direto) e protecao de formula (texto que comeca com = + - @,
 * tab ou CR ganha um apostrofo na frente).
 */
import { salvarBlob } from "../api/servicos";

export type Celula = string | number | boolean | null | undefined;

export function seguro(valor: Celula): string {
  if (valor === null || valor === undefined) return "";
  if (typeof valor === "boolean") return valor ? "sim" : "não";
  if (typeof valor === "number") return String(valor).replace(".", ",");
  return /^[=+\-@\t\r]/.test(valor) ? `'${valor}` : valor;
}

function campo(valor: Celula): string {
  const texto = seguro(valor);
  return /[";\r\n]/.test(texto) ? `"${texto.replace(/"/g, '""')}"` : texto;
}

export function gerarCsv(colunas: string[], linhas: Celula[][]): string {
  return "﻿" + [colunas, ...linhas].map((l) => l.map(campo).join(";")).join("\r\n") + "\r\n";
}

export function baixarCsv(nome: string, colunas: string[], linhas: Celula[][]): void {
  salvarBlob(new Blob([gerarCsv(colunas, linhas)], { type: "text/csv;charset=utf-8" }), nome);
}
