import { API, type Cenario, type Modo } from './config';

export class ErroApi extends Error {
  constructor(public status: number, public detalhe: unknown) {
    super(typeof detalhe === 'string' ? detalhe : `Erro ${status}`);
  }
}

async function req<T>(caminho: string, corpo?: unknown): Promise<T> {
  const r = await fetch(`${API}${caminho}`, {
    method: corpo === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: corpo === undefined ? undefined : JSON.stringify(corpo),
  });
  const json = await r.json().catch(() => null);
  if (!r.ok) throw new ErroApi(r.status, json?.detail ?? json);
  return json as T;
}

export async function online(): Promise<boolean> {
  try {
    const r = await fetch(`${API}/api/health`, { signal: AbortSignal.timeout(1500) });
    return r.ok;
  } catch {
    return false;
  }
}

export interface Jogador { player_id: string; apelido: string; ranqueado_disponivel: boolean }
export interface Sessao {
  session_id: string; modo: Modo; seed: number; duracao_s: number; ranqueado: boolean;
  fases: { cenario: Cenario; duracao_s: number }[];
}
export interface LinhaRanking { pos: number; apelido: string; session_id: string; score: number; precisao: number; reacao_ms: number; status: string }

export const api = {
  cadastrar: (d: { apelido: string; nome: string; contato: string; rank_declarado: string; consentimento: boolean }) =>
    req<Jogador>('/api/players', d),
  novaSessao: (d: { player_id?: string; modo?: Cenario; ranqueado: boolean; duracao_s?: number; bot?: boolean }) => req<Sessao>('/api/sessions', d),
  ranking: (limite = 100) => req<LinhaRanking[]>(`/api/leaderboard?limite=${limite}`),
};
