/**
 * API Helper para comunicação com o backend FastAPI
 * ===================================================
 */

// URL base da API (definida em .env.local)
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

// =============================================================================
// Auth Token Management
// =============================================================================

let authToken: string | null = null;

/**
 * Define o token de autenticação JWT
 */
export function setAuthToken(token: string | null): void {
  authToken = token;
  if (typeof window !== "undefined") {
    if (token) {
      localStorage.setItem("auth_token", token);
    } else {
      localStorage.removeItem("auth_token");
    }
  }
}

/**
 * Obtém o token de autenticação
 */
export function getAuthToken(): string | null {
  if (authToken) return authToken;
  
  if (typeof window !== "undefined") {
    authToken = localStorage.getItem("auth_token");
  }
  return authToken;
}

/**
 * Limpa o token de autenticação (logout)
 */
export function clearAuthToken(): void {
  authToken = null;
  if (typeof window !== "undefined") {
    localStorage.removeItem("auth_token");
  }
}

/**
 * Verifica se o usuário está autenticado
 */
export function isAuthenticated(): boolean {
  return !!getAuthToken();
}

/**
 * Retorna os headers de autenticação JWT para o dashboard
 */
function getJwtAuthHeaders(): HeadersInit {
  const token = getAuthToken();
  const headers: HeadersInit = {
    "Accept": "application/json",
  };
  
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  
  return headers;
}

// =============================================================================
// Auth Endpoints
// =============================================================================

/**
 * Interface para credenciais de login
 */
export interface LoginCredentials {
  email: string;
  password: string;
}

/**
 * Interface para dados de registro
 */
export interface RegisterData {
  email: string;
  password: string;
  organization_name: string;
}

/**
 * Interface para resposta de token
 */
export interface TokenResponse {
  access_token: string;
  token_type: string;
}

/**
 * Interface para dados do usuário
 */
export interface UserData {
  id: number;
  email: string;
  organization_id: number;
  organization_name: string | null;
  plan: string | null;
  monthly_limit?: number | null;
  batch_limit?: number | null;
  role: string;
  is_active: boolean;
  created_at: string;
  impersonated?: boolean;
  actor_user_id?: number | null;
  actor_email?: string | null;
  /** False para organizações que não devem ver ofertas no painel. */
  show_upgrade_notices?: boolean;
}

/**
 * Faz login e retorna o token JWT
 */
export async function login(credentials: LoginCredentials): Promise<TokenResponse> {
  const url = `${API_BASE_URL}/v1/auth/login`;
  
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(credentials),
    });
    
    if (!response.ok) {
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }
      
      throw new ApiError(
        detail || "Email ou senha incorretos",
        response.status,
        detail
      );
    }
    
    const data: TokenResponse = await response.json();
    
    // Salvar token automaticamente
    setAuthToken(data.access_token);
    
    return data;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Registra um novo usuário e organização
 */
export async function register(data: RegisterData): Promise<TokenResponse> {
  const url = `${API_BASE_URL}/v1/auth/register`;
  
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(data),
    });
    
    if (!response.ok) {
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }
      
      throw new ApiError(
        detail || "Erro ao criar conta",
        response.status,
        detail
      );
    }
    
    const tokenData: TokenResponse = await response.json();
    
    // Salvar token automaticamente (login automático)
    setAuthToken(tokenData.access_token);
    
    return tokenData;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Obtém os dados do usuário autenticado
 */
export async function getCurrentUser(): Promise<UserData> {
  const url = `${API_BASE_URL}/v1/auth/me`;
  
  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });
    
    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }
      
      throw new ApiError(
        `Erro ao obter dados do usuário: ${response.status}`,
        response.status,
        detail
      );
    }
    
    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Atualiza dados do usuário/organização
 */
export interface UpdateUserPayload {
  email?: string;
  organization_name?: string;
}

export async function updateCurrentUser(payload: UpdateUserPayload): Promise<UserData> {
  const url = `${API_BASE_URL}/v1/auth/me`;

  try {
    const response = await fetch(url, {
      method: "PUT",
      headers: {
        ...getJwtAuthHeaders(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }

      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao atualizar usuário: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Faz logout limpando o token
 */
export function logout(): void {
  clearAuthToken();
}

// =============================================================================
// Password Reset
// =============================================================================

/**
 * Solicita recuperação de senha (e-mail com link)
 */
export async function requestPasswordReset(email: string): Promise<{ detail: string }> {
  const url = `${API_BASE_URL}/v1/auth/forgot-password`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ email }),
    });

    if (!response.ok) {
      if (response.status === 429) {
        let detail: string | undefined;
        try {
          const errorBody = await response.json();
          detail = errorBody.detail;
        } catch {
          // ignore
        }
        throw new ApiError(
          detail || "Muitas tentativas. Aguarde antes de tentar novamente.",
          429,
          detail,
        );
      }

      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // ignore
      }
      throw new ApiError(
        detail || `Erro ao solicitar recuperação: ${response.status}`,
        response.status,
        detail,
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido",
    );
  }
}

/**
 * Redefine a senha usando o token recebido por e-mail
 */
export async function resetPassword(
  token: string,
  newPassword: string,
): Promise<{ detail: string }> {
  const url = `${API_BASE_URL}/v1/auth/reset-password`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Accept": "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ token, new_password: newPassword }),
    });

    if (!response.ok) {
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // ignore
      }
      throw new ApiError(
        detail || `Erro ao redefinir senha: ${response.status}`,
        response.status,
        detail,
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido",
    );
  }
}

// =============================================================================
// Product/GTIN Types and Helpers
// =============================================================================

/**
 * Interface do produto retornado pela API
 */
export interface ApiProduct {
  gtin: string;
  gtin_type: number | null;
  brand: string | null;
  product_name: string | null;
  origin_country: string | null;
  ncm: string | null;
  cest: string[] | null;
  gross_weight_value: number | null;
  gross_weight_unit: string | null;
}

/**
 * Interface do produto formatado para o frontend
 * (compatível com a estrutura usada nos componentes)
 */
export interface Product {
  gtin: string;
  gtin_type: string;
  brand: string;
  product_name: string;
  origin_country: string;
  ncm: string;
  ncm_formatted: string;
  cest: string[];
  gross_weight: {
    value: number;
    unit: string;
  };
}

/**
 * Classe de erro para API
 */
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public detail?: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/**
 * Formata o código NCM para o padrão XXXX.XX.XX
 */
function formatNcm(ncm: string | null): string {
  if (!ncm) return "";
  // Remove caracteres não numéricos
  const digits = ncm.replace(/\D/g, "");
  if (digits.length !== 8) return ncm;
  // Formata: XXXX.XX.XX
  return `${digits.slice(0, 4)}.${digits.slice(4, 6)}.${digits.slice(6, 8)}`;
}

/**
 * Transforma o produto da API para o formato do frontend
 */
function transformProduct(apiProduct: ApiProduct): Product {
  // Garantir que cest seja sempre um array
  let cestArray: string[] = [];
  if (apiProduct.cest) {
    if (Array.isArray(apiProduct.cest)) {
      cestArray = apiProduct.cest;
    } else if (typeof apiProduct.cest === 'string') {
      // Se vier como string, tentar parsear
      cestArray = [apiProduct.cest];
    }
  }
  
  return {
    gtin: apiProduct.gtin,
    gtin_type: apiProduct.gtin_type?.toString() || "13",
    brand: apiProduct.brand || "",
    product_name: apiProduct.product_name || "",
    origin_country: apiProduct.origin_country || "",
    ncm: apiProduct.ncm || "",
    ncm_formatted: formatNcm(apiProduct.ncm),
    cest: cestArray,
    gross_weight: {
      value: apiProduct.gross_weight_value || 0,
      unit: apiProduct.gross_weight_unit || "GRM",
    },
  };
}

// =============================================================================
// Dashboard GTIN Endpoint (usa JWT)
// =============================================================================

/**
 * Consulta um produto pelo GTIN via dashboard (usa JWT)
 * 
 * @param gtin - Código GTIN do produto
 * @returns Produto encontrado
 * @throws ApiError se o produto não for encontrado ou houver erro
 */
export async function fetchGtinDashboard(gtin: string): Promise<Product> {
  const url = `${API_BASE_URL}/v1/dashboard/gtins/${encodeURIComponent(gtin)}`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      if (response.status === 404) {
        throw new ApiError("GTIN não encontrado", 404);
      }
      
      // Tenta extrair detalhes do erro
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao consultar API: ${response.status}`,
        response.status,
        detail
      );
    }

    const apiProduct: ApiProduct = await response.json();
    return transformProduct(apiProduct);
  } catch (error) {
    // Re-lança ApiError como está
    if (error instanceof ApiError) {
      throw error;
    }

    // Erro de rede ou outro erro
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

// Alias para compatibilidade - agora usa endpoint de dashboard
export const fetchGtin = fetchGtinDashboard;

// =============================================================================
// Primeiros passos (dashboard)
// =============================================================================

export interface OnboardingStatus {
  first_query_done: boolean;
  has_active_key: boolean;
  sample_gtin: string;
  api_key_masked: string | null;
  /** Só vem preenchida para a chave criada no cadastro e ainda não usada pela API. */
  api_key: string | null;
}

/**
 * Estado do passo "consulte seu primeiro GTIN". Não consome cota.
 */
export async function getOnboardingStatus(): Promise<OnboardingStatus> {
  const url = `${API_BASE_URL}/v1/dashboard/onboarding`;
  const response = await fetch(url, {
    method: "GET",
    headers: getJwtAuthHeaders(),
  });

  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
      throw new ApiError("Sessão expirada", 401);
    }
    let detail: string | undefined;
    try {
      detail = (await response.json()).detail;
    } catch {
      // Ignora corpo inválido
    }
    throw new ApiError(`Erro ao carregar primeiros passos: ${response.status}`, response.status, detail);
  }

  return response.json();
}

// =============================================================================
// Dashboard GTIN Batch Endpoint (usa JWT)
// =============================================================================

/**
 * Interface para resposta de batch do dashboard (raw da API)
 */
interface ApiBatchResponseItem {
  gtin: string;
  found: boolean;
  product: ApiProduct | null;
}

interface ApiBatchResponse {
  total_requested: number;
  total_found: number;
  results: ApiBatchResponseItem[];
}

/**
 * Consulta múltiplos GTINs via dashboard (usa JWT).
 * A quantidade máxima é o limite de batch do plano da organização.
 * Apenas GTINs encontrados consomem cota mensal.
 */
export async function fetchGtinBatchDashboard(gtins: string[]): Promise<BatchResponse> {
  const url = `${API_BASE_URL}/v1/dashboard/gtins/batch`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        ...getJwtAuthHeaders(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ gtins }),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }

      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao consultar lote: ${response.status}`,
        response.status,
        detail
      );
    }

    const apiResponse: ApiBatchResponse = await response.json();

    // Transformar cada produto encontrado para o formato do frontend
    const results: BatchResult[] = apiResponse.results.map((item) => ({
      gtin: item.gtin,
      found: item.found,
      product: item.found && item.product ? transformProduct(item.product) : null,
    }));

    return {
      total_requested: apiResponse.total_requested,
      total_found: apiResponse.total_found,
      results,
    };
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

// =============================================================================
// Public GTIN Endpoint (sem autenticação)
// =============================================================================

/**
 * Consulta pública de produto por GTIN (sem autenticação).
 * 
 * Endpoint público para consultas gratuitas na landing page.
 * Rate limit: 30 requisições por minuto por IP.
 * 
 * @param gtin - Código GTIN do produto
 * @returns Produto encontrado
 * @throws ApiError se o produto não for encontrado ou houver erro
 */
export async function fetchGtinPublic(gtin: string): Promise<Product> {
  const url = `${API_BASE_URL}/v1/public/gtins/${encodeURIComponent(gtin)}`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: {
        "Accept": "application/json",
      },
    });

    if (!response.ok) {
      if (response.status === 404) {
        throw new ApiError("GTIN não encontrado", 404);
      }
      if (response.status === 400) {
        throw new ApiError("GTIN inválido", 400);
      }
      if (response.status === 429) {
        let detail: string | undefined;
        try {
          const errorBody = await response.json();
          detail = errorBody.detail;
        } catch {
          // ignora erro ao parsear
        }
        throw new ApiError(
          detail || "Limite de requisições excedido. Tente novamente em alguns instantes.",
          429,
          detail
        );
      }
      
      // Tenta extrair detalhes do erro
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao consultar API: ${response.status}`,
        response.status,
        detail
      );
    }

    const apiProduct: ApiProduct = await response.json();
    return transformProduct(apiProduct);
  } catch (error) {
    // Re-lança ApiError como está
    if (error instanceof ApiError) {
      throw error;
    }

    // Erro de rede ou outro erro
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Verifica a saúde da API
 * 
 * @returns true se a API está saudável
 */
export async function fetchHealth(): Promise<boolean> {
  const url = `${API_BASE_URL}/health`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: {
        "Accept": "application/json",
      },
    });

    return response.ok;
  } catch {
    return false;
  }
}

/**
 * Interface para resposta de batch
 */
export interface BatchResult {
  gtin: string;
  found: boolean;
  product: Product | null;
}

export interface BatchResponse {
  total_requested: number;
  total_found: number;
  results: BatchResult[];
}

// =============================================================================
// Dashboard API Keys (usa JWT)
// =============================================================================

/**
 * Interface de API Key retornada pelo backend
 */
export interface DashboardApiKey {
  id: number;
  name: string | null;
  masked_key: string;
  status: "active" | "revoked";
  created_at: string;
  last_used_at: string | null;
  /** "oauth" = conexão de um assistente de IA (Claude, ChatGPT), criada ao autorizar o conector. */
  source?: "manual" | "oauth";
}

/**
 * Interface de API Key criada (com key completa)
 */
export interface DashboardApiKeyCreated extends DashboardApiKey {
  key: string; // Key completa - mostrada apenas uma vez!
}

export interface DashboardApiKeysPage {
  items: DashboardApiKey[];
  page: number;
  per_page: number;
  total: number;
  active_count: number;
  active_limit: number;
}

/**
 * Lista todas as API keys do dashboard
 * 
 * @returns Lista de API keys
 */
export async function getDashboardApiKeys(params?: {
  page?: number;
  per_page?: number;
}): Promise<DashboardApiKeysPage> {
  const searchParams = new URLSearchParams();
  if (params?.page) searchParams.set("page", String(params.page));
  if (params?.per_page) searchParams.set("per_page", String(params.per_page));

  const query = searchParams.toString();
  const url = `${API_BASE_URL}/v1/dashboard/api-keys${query ? `?${query}` : ""}`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao buscar API keys: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Cria uma nova API key
 * 
 * @param name - Nome opcional para a chave
 * @returns API key criada com a key completa
 */
export async function createDashboardApiKey(name?: string): Promise<DashboardApiKeyCreated> {
  const url = `${API_BASE_URL}/v1/dashboard/api-keys`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        ...getJwtAuthHeaders(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ name: name || "Nova chave" }),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao criar API key: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Revoga uma API key
 * 
 * @param id - ID da API key a ser revogada
 * @returns API key atualizada
 */
export async function revokeDashboardApiKey(id: number): Promise<DashboardApiKey> {
  const url = `${API_BASE_URL}/v1/dashboard/api-keys/${id}/revoke`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao revogar API key: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

// =============================================================================
// Métricas de Uso (usa JWT)
// =============================================================================

/**
 * Interface para uso diário
 */
export interface DailyUsage {
  date: string;
  success_count: number;
  error_count: number;
  total_count: number;
}

/**
 * Interface para resumo de uso por API key
 */
export interface ApiKeyUsageSummary {
  api_key_id: number;
  api_key_name: string | null;
  total_success: number;
  total_error: number;
  total_calls: number;
}

/**
 * Interface para resposta de resumo de uso
 */
export interface UsageSummaryResponse {
  period_days: number;
  start_date: string;
  end_date: string;
  total_success: number;
  total_error: number;
  total_calls: number;
  by_api_key: ApiKeyUsageSummary[];
}

/**
 * Interface para resposta de série diária
 */
export interface ApiKeySeries {
  api_key_id: number;
  api_key_name: string | null;
  total_success: number;
  total_error: number;
  series: DailyUsage[];
}

export interface DailySeriesResponse {
  start_date: string;
  end_date: string;
  total_days: number;
  series: DailyUsage[];
  by_api_key?: ApiKeySeries[];
}

/**
 * Interface para série diária de uma API key
 */
export interface ApiKeyDailySeriesResponse {
  api_key_id: number;
  api_key_name: string | null;
  start_date: string;
  end_date: string;
  total_days: number;
  total_success: number;
  total_error: number;
  series: DailyUsage[];
}

/**
 * Obtém resumo de uso agregado
 * 
 * @param days - Número de dias para o período (padrão: 7). Ignorado se startDate for informado.
 * @param startDate - Data inicial YYYY-MM-DD (opcional)
 * @param endDate - Data final YYYY-MM-DD (opcional)
 * @returns Resumo de uso agregado
 */
export async function getUsageSummary(
  days: number = 7,
  startDate?: string,
  endDate?: string
): Promise<UsageSummaryResponse> {
  const params = new URLSearchParams();
  if (startDate) params.append("start_date", startDate);
  if (endDate) params.append("end_date", endDate);
  if (!startDate) params.append("days", String(days));
  const url = `${API_BASE_URL}/v1/metrics/summary?${params.toString()}`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao buscar resumo de uso: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Obtém série diária de uso agregado
 * 
 * @param startDate - Data inicial (opcional)
 * @param endDate - Data final (opcional)
 * @returns Série diária de uso
 */
export async function getUsageDaily(startDate?: string, endDate?: string): Promise<DailySeriesResponse> {
  let url = `${API_BASE_URL}/v1/metrics/daily`;
  const params = new URLSearchParams();
  
  if (startDate) params.append("start_date", startDate);
  if (endDate) params.append("end_date", endDate);
  
  if (params.toString()) {
    url += `?${params.toString()}`;
  }

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao buscar série diária: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Obtém série diária de uso de uma API key específica
 * 
 * @param apiKeyId - ID da API key
 * @param startDate - Data inicial (opcional)
 * @param endDate - Data final (opcional)
 * @returns Série diária de uso da API key
 */
export async function getUsageByApiKey(
  apiKeyId: number,
  startDate?: string,
  endDate?: string
): Promise<ApiKeyDailySeriesResponse> {
  let url = `${API_BASE_URL}/v1/metrics/api-keys/${apiKeyId}`;
  const params = new URLSearchParams();
  
  if (startDate) params.append("start_date", startDate);
  if (endDate) params.append("end_date", endDate);
  
  if (params.toString()) {
    url += `?${params.toString()}`;
  }

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      if (response.status === 404) {
        throw new ApiError("API key não encontrada", 404);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao buscar uso da API key: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

// =============================================================================
// Billing & Subscription (usa JWT)
// =============================================================================

/**
 * Interface para dados da subscription
 */
export interface SubscriptionData {
  plan: string;
  status: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  monthly_limit: number;
  batch_limit: number;
  api_key_limit: number;
}

/**
 * Interface para invoice
 */
export interface InvoiceData {
  id: string;
  date: string;
  amount: number;
  status: string;
  invoice_pdf: string | null;
}

/**
 * Interface para método de pagamento
 */
export interface PaymentMethodData {
  id: string;
  brand: string;
  last4: string;
  exp_month: number;
  exp_year: number;
  is_default: boolean;
}

/**
 * Interface para dados completos de billing
 */
export interface BillingData {
  subscription: SubscriptionData;
  invoices: InvoiceData[];
  payment_methods: PaymentMethodData[];
}

/**
 * Obtém dados de billing (subscription, invoices, payment methods)
 */
export async function getBillingData(): Promise<BillingData> {
  const url = `${API_BASE_URL}/api/v1/billing/data`;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        `Erro ao buscar dados de billing: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Interface para resposta de checkout session
 */
export interface CheckoutSessionResponse {
  url: string;
  session_id: string;
}

/**
 * Cria uma sessão de checkout do Stripe
 * 
 * @param plan - Plano desejado (basic, starter, pro, advanced)
 * @returns URL do checkout e session ID
 */
export async function createCheckoutSession(plan: string): Promise<CheckoutSessionResponse> {
  const url = `${API_BASE_URL}/api/v1/billing/checkout-session`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        ...getJwtAuthHeaders(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ plan }),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao criar sessão de checkout: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Troca o plano de uma assinatura existente via Portal do Stripe.
 * Retorna portal_url quando o cliente precisa confirmar a troca no Portal.
 * Para downgrade para free (sem portal_url), a troca ocorre imediatamente.
 *
 * @param newPlan - Novo plano (free, basic, starter, pro, advanced)
 */
export async function switchPlan(newPlan: string): Promise<{ message: string; portal_url?: string | null }> {
  const url = `${API_BASE_URL}/api/v1/billing/switch-plan`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        ...getJwtAuthHeaders(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ new_plan: newPlan }),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }

      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao trocar de plano: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

/**
 * Interface para resposta de portal de billing
 */
export interface BillingPortalResponse {
  url: string;
}

/**
 * Cria uma sessão do portal de billing do Stripe
 * 
 * @returns URL do portal de billing
 */
export async function createBillingPortalSession(): Promise<BillingPortalResponse> {
  const url = `${API_BASE_URL}/api/v1/billing/customer-portal`;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: getJwtAuthHeaders(),
    });

    if (!response.ok) {
      if (response.status === 401) {
        clearAuthToken();
        throw new ApiError("Sessão expirada", 401);
      }
      
      let detail: string | undefined;
      try {
        const errorBody = await response.json();
        detail = errorBody.detail;
      } catch {
        // Ignora erro ao parsear resposta
      }

      throw new ApiError(
        detail || `Erro ao criar portal de billing: ${response.status}`,
        response.status,
        detail
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }
}

// =============================================================================
// Admin endpoints (require role=admin)
// =============================================================================

export interface AdminUserItem {
  id: number;
  email: string;
  organization_id: number;
  organization_name: string | null;
  plan: string | null;
  subscription_status: string | null;
  cancel_at_period_end: boolean;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface AdminUsersPage {
  items: AdminUserItem[];
  page: number;
  per_page: number;
  total: number;
}

export interface AdminOrganizationItem {
  id: number;
  name: string;
  plan: string;
  created_at: string;
  batch_limit_override: number | null;
  monthly_limit_override: number | null;
  stripe_customer_id: string | null;
  stripe_subscription_id: string | null;
  subscription_status: string | null;
  cancel_at_period_end: boolean;
  current_period_end: string | null;
  default_payment_method: string | null;
  enterprise_price_id: string | null;
  enterprise_amount_cents: number | null;
}

export interface AdminOrganizationsPage {
  items: AdminOrganizationItem[];
  page: number;
  per_page: number;
  total: number;
}

async function adminFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: { ...getJwtAuthHeaders(), ...(init?.headers || {}) },
  });

  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
      throw new ApiError("Sessão expirada", 401);
    }
    let detail: string | undefined;
    try { const b = await response.json(); detail = b.detail; } catch { /* ignore */ }
    throw new ApiError(detail || `Erro ${response.status}`, response.status, detail);
  }

  return response.json();
}

export type AdminUserListParams = {
  page?: number;
  per_page?: number;
  q?: string;
  user_id?: number;
  organization_id?: number;
  role?: string;
  is_active?: boolean;
  plan?: string;
  subscription_status?: string;
  created_from?: string;
  created_to?: string;
};

function buildAdminUserQuery(params?: AdminUserListParams): string {
  const sp = new URLSearchParams();
  if (params?.page) sp.set("page", String(params.page));
  if (params?.per_page) sp.set("per_page", String(params.per_page));
  if (params?.q) sp.set("q", params.q);
  if (params?.user_id != null) sp.set("user_id", String(params.user_id));
  if (params?.organization_id != null) sp.set("organization_id", String(params.organization_id));
  if (params?.role) sp.set("role", params.role);
  if (params?.is_active != null) sp.set("is_active", String(params.is_active));
  if (params?.plan) sp.set("plan", params.plan);
  if (params?.subscription_status) sp.set("subscription_status", params.subscription_status);
  if (params?.created_from) sp.set("created_from", params.created_from);
  if (params?.created_to) sp.set("created_to", params.created_to);
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export function adminListUsers(params?: AdminUserListParams) {
  return adminFetch<AdminUsersPage>(`/v1/admin/users${buildAdminUserQuery(params)}`);
}

function filenameFromContentDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8?.[1]) return decodeURIComponent(utf8[1]);
  const ascii = header.match(/filename="?([^";]+)"?/i);
  return ascii?.[1]?.trim() || fallback;
}

export async function adminExportUsers(params?: Omit<AdminUserListParams, "page" | "per_page">): Promise<void> {
  const url = `${API_BASE_URL}/v1/admin/users/export${buildAdminUserQuery(params)}`;
  const response = await fetch(url, { headers: getJwtAuthHeaders() });

  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
      throw new ApiError("Sessão expirada", 401);
    }
    let detail: string | undefined;
    try {
      const body = await response.json();
      detail = body.detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(detail || `Erro ${response.status}`, response.status, detail);
  }

  const blob = await response.blob();
  const downloadUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = downloadUrl;
  a.download = filenameFromContentDisposition(
    response.headers.get("Content-Disposition"),
    `usuarios_${new Date().toISOString().slice(0, 10)}.csv`,
  );
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(downloadUrl);
}

export function adminUpdateUser(userId: number, data: { is_active?: boolean; role?: string; new_password?: string }) {
  return adminFetch<AdminUserItem>(`/v1/admin/users/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export function adminImpersonateUser(userId: number) {
  return adminFetch<TokenResponse>(`/v1/admin/users/${userId}/impersonate`, { method: "POST" });
}

export function adminListOrganizations(params?: {
  page?: number;
  per_page?: number;
  q?: string;
  plan?: string;
  org_id?: number;
}) {
  const sp = new URLSearchParams();
  if (params?.page) sp.set("page", String(params.page));
  if (params?.per_page) sp.set("per_page", String(params.per_page));
  if (params?.q) sp.set("q", params.q);
  if (params?.plan) sp.set("plan", params.plan);
  if (params?.org_id != null) sp.set("org_id", String(params.org_id));
  const qs = sp.toString();
  return adminFetch<AdminOrganizationsPage>(`/v1/admin/organizations${qs ? `?${qs}` : ""}`);
}

export function adminUpdateOrganization(orgId: number, data: Record<string, unknown>) {
  return adminFetch<AdminOrganizationItem>(`/v1/admin/organizations/${orgId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export interface AdminEnterpriseUpgradeLinkResponse {
  message: string;
  portal_url: string;
  organization_id: number;
  amount_cents: number;
  currency: string;
  price_id: string;
  batch_limit_override: number | null;
  monthly_limit_override: number | null;
}

/**
 * Gera um link do Portal de Cobrança do Stripe restrito à troca para um Price
 * Enterprise dedicado (criado com o valor negociado) na assinatura existente.
 * Nada é cobrado ao chamar este endpoint: o próprio cliente deve abrir o link
 * e confirmar, momento em que o Stripe cobra o ajuste proporcional
 * imediatamente. Exclusivo para administradores.
 */
export function adminProvisionEnterprise(
  orgId: number,
  data: {
    amount_cents: number;
    batch_limit_override?: number | null;
    monthly_limit_override?: number | null;
  },
) {
  return adminFetch<AdminEnterpriseUpgradeLinkResponse>(
    `/v1/admin/organizations/${orgId}/provision-enterprise`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    },
  );
}

export type MonitoringStatus = "ok" | "warn" | "error" | "disabled";

export interface MonitoringBlock<T = Record<string, unknown>> {
  status: MonitoringStatus;
  error: string | null;
  data: T;
}

export interface AdminMonitoringResponse {
  generated_at: string;
  app: MonitoringBlock<{
    pid: number;
    uptime_seconds: number;
    started_at: string;
    python: string;
    web_concurrency: string | null;
  }>;
  pool: MonitoringBlock<{
    pool_size: number;
    max_overflow: number;
    capacity: number;
    timeout_seconds: number;
    recycle_seconds: number;
    checked_out: number;
    checked_in: number;
    overflow_in_use: number;
    usage_ratio: number;
    peak_checked_out: number;
    peak_ratio: number;
    note: string;
  }>;
  db_connections: MonitoringBlock<{
    active: number;
    idle: number;
    idle_in_transaction: number;
    total: number;
    max_connections: number;
    oldest_connection_seconds: number;
    oldest_idle_in_transaction_seconds: number;
    recycle_seconds: number;
    note: string;
  }>;
  postgres: MonitoringBlock<{
    latency_ms?: number;
    shared_buffers?: string;
    work_mem?: string;
    max_connections?: number;
  }>;
  redis: MonitoringBlock<{
    enabled?: boolean;
    connected?: boolean;
    latency_ms?: number;
    note?: string;
  }>;
  stripe: MonitoringBlock<{
    configured?: Record<string, boolean>;
    note?: string;
  }>;
}

export type AdminBulkQuoteLine = { quantity: number; unit_price: string; subtotal: string };

export type AdminBulkEnrichResponse = {
  total_rows: number;
  unique_valid: number;
  duplicates: number;
  invalid: number;
  invalid_examples: string[];
  found: number;
  not_found: number;
  quote_lines: AdminBulkQuoteLine[];
  quote_total: string;
  quote_total_cents: number;
  custom_quote: boolean;
  self_service_max: number;
  csv: string;
};

/** Entrega do Bulk: envia o CSV do cliente e recebe resumo, orçamento e CSV enriquecido. */
export function adminBulkEnrich(filename: string, content: string) {
  return adminFetch<AdminBulkEnrichResponse>("/v1/admin/bulk/enrich", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, content }),
  });
}

export function adminGetMonitoring() {
  return adminFetch<AdminMonitoringResponse>("/v1/admin/monitoring");
}


// =============================================================================
// Conector MCP: tela de consentimento OAuth (usa JWT)
// =============================================================================

/** Pedido de acesso de um assistente de IA, mostrado em /oauth/autorizar. */
export interface OAuthAuthorizationRequest {
  request_id: string;
  client_name: string;
  /** Para onde o navegador volta depois (ex.: "claude.ai"). */
  redirect_host: string;
  scopes: string[];
  user_email: string;
  organization_name: string;
  expires_at: string;
}

async function oauthConsentFetch<T>(path: string, method: "GET" | "POST"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/v1/oauth/requests/${path}`, {
      method,
      headers: getJwtAuthHeaders(),
    });
  } catch (error) {
    throw new ApiError(
      "Erro de conexão com o servidor",
      0,
      error instanceof Error ? error.message : "Erro desconhecido"
    );
  }

  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
      throw new ApiError("Sessão expirada", 401);
    }
    let detail: string | undefined;
    try {
      detail = (await response.json()).detail;
    } catch {
      // Ignora erro ao parsear resposta
    }
    throw new ApiError(`Erro na autorização: ${response.status}`, response.status, detail);
  }
  return (await response.json()) as T;
}

export function getOAuthAuthorizationRequest(requestId: string): Promise<OAuthAuthorizationRequest> {
  return oauthConsentFetch(encodeURIComponent(requestId), "GET");
}

/** Permite o acesso; devolve a URL do assistente para onde o navegador deve ir. */
export async function approveOAuthAuthorizationRequest(requestId: string): Promise<string> {
  const body = await oauthConsentFetch<{ redirect_url: string }>(
    `${encodeURIComponent(requestId)}/approve`,
    "POST"
  );
  return body.redirect_url;
}

/** Recusa o acesso; devolve a URL do assistente (com error=access_denied). */
export async function denyOAuthAuthorizationRequest(requestId: string): Promise<string> {
  const body = await oauthConsentFetch<{ redirect_url: string }>(
    `${encodeURIComponent(requestId)}/deny`,
    "POST"
  );
  return body.redirect_url;
}
