const CACHE_DATABASE = "mss-api-cache";
const CACHE_STORE = "responses";
const PERSISTENT_CACHE_MAX_AGE = 30 * 24 * 60 * 60 * 1000;

export function createApiClient({
  getApiKey,
  onUnauthorized,
  onStale = () => {},
  onRevalidated = () => {},
  onRevalidationError = () => {},
  fetchImpl = fetch,
  indexedDBImpl = globalThis.indexedDB,
  cryptoImpl = globalThis.crypto
}) {
  const responseCache = new Map();
  const responseCacheTimes = new Map();
  const inFlightRequests = new Map();
  const responseCacheTtl = 60_000;
  let databasePromise;
  let requestGeneration = 0;
  let persistentCacheBypassed = false;
  let storageWarningShown = false;

  function warnStorage(error) {
    if (storageWarningShown) return;
    storageWarningShown = true;
    console.warn("No se pudo usar la caché persistente del navegador.", error);
  }

  function openDatabase() {
    if (!indexedDBImpl) {
      warnStorage(new Error("IndexedDB no está disponible."));
      return Promise.resolve(null);
    }
    if (databasePromise) return databasePromise;
    databasePromise = new Promise((resolve, reject) => {
      const request = indexedDBImpl.open(CACHE_DATABASE, 1);
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(CACHE_STORE)) {
          database.createObjectStore(CACHE_STORE, { keyPath: "key" });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error("La base de caché está bloqueada."));
    });
    databasePromise.catch(error => {
      databasePromise = undefined;
      warnStorage(error);
    });
    return databasePromise;
  }

  async function cacheNamespace(apiKey) {
    if (!cryptoImpl?.subtle || !globalThis.TextEncoder) {
      warnStorage(new Error("Web Crypto no está disponible."));
      return null;
    }
    try {
      const bytes = new TextEncoder().encode(apiKey);
      const digest = await cryptoImpl.subtle.digest("SHA-256", bytes);
      return [...new Uint8Array(digest)]
        .map(value => value.toString(16).padStart(2, "0"))
        .join("");
    } catch (error) {
      warnStorage(error);
      return null;
    }
  }

  async function readPersistent(key) {
    try {
      const database = await openDatabase();
      if (!database) return null;
      return await new Promise((resolve, reject) => {
        const transaction = database.transaction(CACHE_STORE, "readonly");
        const request = transaction.objectStore(CACHE_STORE).get(key);
        request.onsuccess = () => {
          resolve(request.result || null);
        };
        request.onerror = () => reject(request.error);
      });
    } catch (error) {
      warnStorage(error);
      return null;
    }
  }

  async function writePersistent(record) {
    try {
      const database = await openDatabase();
      if (!database) return;
      await new Promise((resolve, reject) => {
        const transaction = database.transaction(CACHE_STORE, "readwrite");
        const request = transaction.objectStore(CACHE_STORE).put(record);
        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
      });
    } catch (error) {
      warnStorage(error);
    }
  }

  async function deletePersistent(key) {
    try {
      const database = await openDatabase();
      if (!database) return;
      await new Promise((resolve, reject) => {
        const transaction = database.transaction(CACHE_STORE, "readwrite");
        const request = transaction.objectStore(CACHE_STORE).delete(key);
        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
      });
    } catch (error) {
      warnStorage(error);
    }
  }

  async function clearPersistent() {
    try {
      const database = await openDatabase();
      if (!database) return;
      await new Promise((resolve, reject) => {
        const transaction = database.transaction(CACHE_STORE, "readwrite");
        const request = transaction.objectStore(CACHE_STORE).clear();
        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
      });
    } catch (error) {
      warnStorage(error);
    }
  }

  async function fetchPayload(url, key, apiKey, namespace, cached, generation) {
    const headers = { "X-API-Key": apiKey };
    if (cached?.etag) headers["If-None-Match"] = cached.etag;
    const response = await fetchImpl(url, { headers });
    if (response.status === 401) {
      if (generation === requestGeneration) onUnauthorized();
      throw new Error("La clave no es válida.");
    }
    if (response.status === 304) {
      if (!cached) throw new Error("El servidor devolvió 304 sin una copia local.");
      const record = { ...cached, storedAt: Date.now() };
      if (generation === requestGeneration) {
        responseCache.set(key, record.payload);
        responseCacheTimes.set(key, record.storedAt);
        if (namespace) await writePersistent(record);
        onRevalidated({ changed: false, url });
      }
      return record.payload;
    }
    if (!response.ok) {
      throw new Error(response.status === 503
        ? "El servicio no está disponible. Comprueba la conexión y la configuración."
        : "No se pudieron cargar las estadísticas. Revisa los filtros.");
    }

    const payload = await response.json();
    const etag = response.headers.get("ETag");
    const storedAt = Date.now();
    if (generation === requestGeneration) {
      responseCache.set(key, payload);
      responseCacheTimes.set(key, storedAt);
      if (namespace) {
        await writePersistent({ key, etag, payload, storedAt });
      }
    }
    const changed = Boolean(cached) && (
      cached.etag && etag
        ? cached.etag !== etag
        : JSON.stringify(cached.payload) !== JSON.stringify(payload)
    );
    if (cached && generation === requestGeneration) onRevalidated({ changed, url });
    return payload;
  }

  async function request(path, params, {
    refresh = false,
    skipPersistentCache = false
  } = {}) {
    const url = `/api/${path}?${params.toString()}`;
    const apiKey = getApiKey();
    const namespace = await cacheNamespace(apiKey);
    const key = `${namespace || "session"}|${url}`;
    if (!refresh && responseCache.has(key)) {
      const cachedAt = responseCacheTimes.get(key) || 0;
      if (Date.now() - cachedAt < responseCacheTtl) {
        return responseCache.get(key);
      }
      responseCache.delete(key);
      responseCacheTimes.delete(key);
    }
    if (!refresh && inFlightRequests.has(key)) return inFlightRequests.get(key);

    const generation = requestGeneration;
    const pending = (async () => {
      let stored = !refresh && !skipPersistentCache
        && !persistentCacheBypassed && namespace
        ? await readPersistent(key)
        : null;
      if (stored && Date.now() - stored.storedAt > PERSISTENT_CACHE_MAX_AGE) {
        await deletePersistent(key);
        stored = null;
      }
      if (stored) {
        responseCache.set(key, stored.payload);
        responseCacheTimes.set(key, stored.storedAt);
        if (Date.now() - stored.storedAt < responseCacheTtl) return stored.payload;

        onStale({ url });
        const background = fetchPayload(
          url,
          key,
          apiKey,
          namespace,
          stored,
          generation,
        );
        inFlightRequests.set(key, background);
        background.then(
          () => {
            if (inFlightRequests.get(key) === background) inFlightRequests.delete(key);
          },
          error => {
            if (generation === requestGeneration) {
              onRevalidationError(error, { url });
            }
            if (inFlightRequests.get(key) === background) inFlightRequests.delete(key);
          },
        );
        return stored.payload;
      }
      return fetchPayload(url, key, apiKey, namespace, null, generation);
    })();
    inFlightRequests.set(key, pending);
    try {
      return await pending;
    } finally {
      if (inFlightRequests.get(key) === pending) inFlightRequests.delete(key);
    }
  }

  function prefetch(path, params) {
    request(path, params).catch(error => {
      console.warn("No se pudo precargar una vista del dashboard.", error);
    });
  }

  function clearCache({
    clearPersistentCache = false,
    bypassPersistentCache = false
  } = {}) {
    requestGeneration += 1;
    responseCache.clear();
    responseCacheTimes.clear();
    inFlightRequests.clear();
    persistentCacheBypassed = bypassPersistentCache || clearPersistentCache;
    if (clearPersistentCache) clearPersistent();
  }

  function allowPersistentCache() {
    persistentCacheBypassed = false;
  }

  return { request, prefetch, clearCache, allowPersistentCache };
}
