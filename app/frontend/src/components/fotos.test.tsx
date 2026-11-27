import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { chaveFoto, useRevogarFotos } from "./fotos";

describe("useRevogarFotos", () => {
  afterEach(() => vi.restoreAllMocks());

  it("revoga o object URL antigo quando um refetch troca o blob, e todos ao desmontar", () => {
    const revogar = vi.spyOn(URL, "revokeObjectURL");
    const qc = new QueryClient();
    const envolver = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { unmount } = renderHook(() => useRevogarFotos(), { wrapper: envolver });

    act(() => void qc.setQueryData(chaveFoto("/api/fotos/1/arquivo"), "blob:velho"));
    expect(revogar).not.toHaveBeenCalled();
    act(() => void qc.setQueryData(chaveFoto("/api/fotos/1/arquivo"), "blob:novo"));
    expect(revogar).toHaveBeenCalledWith("blob:velho");
    expect(revogar).not.toHaveBeenCalledWith("blob:novo");

    unmount();
    expect(revogar).toHaveBeenCalledWith("blob:novo");
  });
});
