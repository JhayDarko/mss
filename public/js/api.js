export function createApiClient({ getApiKey, onUnauthorized, fetchImpl = fetch }) {
  const responseCache = new Map();
  const responseCacheTimes = new Map();
  const inFlightRequests = new Map();
  const responseCacheTtl = 60_000;

  async function request(path, params, { refresh = false } = {}) {
    const url = `/api/${path}?${params.toString()}`;
    if (!refresh && responseCache.has(url)) {
      const cachedAt = responseCacheTimes.get(url) || 0;
      if (Date.now() - cachedAt < responseCacheTtl) {
        return responseCache.get(url);
      }
      responseCache.delete(url);
      responseCacheTimes.delete(url);
    }
    if (!refresh && inFlightRequests.has(url)) return inFlightRequests.get(url);
    const pending = (async () => {
      const response = await fetchImpl(url, {
        headers: { "X-API-Key": getApiKey() }
      });
      if (response.status === 401) {
        onUnauthorized();
        throw new Error("La clave no es válida.");
      }
      if (!response.ok) {
        throw new Error(response.status === 503
          ? "El servicio no está disponible. Comprueba la conexión y la configuración."
          : "No se pudieron cargar las estadísticas. Revisa los filtros.");
      }
      const data = await response.json();
      responseCache.set(url, data);
      responseCacheTimes.set(url, Date.now());
      return data;
    })();
    inFlightRequests.set(url, pending);
    try {
      return await pending;
    } finally {
      inFlightRequests.delete(url);
    }
  }

  function clearCache() {
    responseCache.clear();
    responseCacheTimes.clear();
    inFlightRequests.clear();
  }

  return { request, clearCache };
}
