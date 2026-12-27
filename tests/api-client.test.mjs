import assert from "node:assert/strict";
import test from "node:test";
import { createApiClient } from "../public/js/api.js";

function fakeIndexedDB() {
  const records = new Map();
  const database = {
    objectStoreNames: { contains: () => true },
    transaction() {
      return {
        objectStore() {
          return {
            get(key) {
              const request = {};
              queueMicrotask(() => {
                request.result = records.get(key);
                request.onsuccess?.();
              });
              return request;
            },
            put(record) {
              const request = {};
              queueMicrotask(() => {
                records.set(record.key, structuredClone(record));
                request.onsuccess?.();
              });
              return request;
            },
            clear() {
              const request = {};
              queueMicrotask(() => {
                records.clear();
                request.onsuccess?.();
              });
              return request;
            }
          };
        }
      };
    }
  };
  return {
    records,
    open() {
      const request = {};
      queueMicrotask(() => {
        request.result = database;
        request.onupgradeneeded?.();
        request.onsuccess?.();
      });
      return request;
    }
  };
}

const params = new URLSearchParams({ range: "all" });

test("persists responses, returns stale data immediately, and revalidates by ETag", async () => {
  const indexedDBImpl = fakeIndexedDB();
  let initialHeaders;
  const firstClient = createApiClient({
    fetchImpl: async (_url, options) => {
      initialHeaders = options.headers;
      return new Response(
        JSON.stringify({ total_plays: 10 }),
        { headers: { ETag: 'W/"v1"' } },
      );
    },
    indexedDBImpl
  });
  assert.deepEqual(
    await firstClient.request("summary", params),
    { total_plays: 10 },
  );
  assert.deepEqual(initialHeaders, {});
  const record = [...indexedDBImpl.records.values()][0];
  record.storedAt = Date.now() - 120_000;

  let releaseFetch;
  let requestHeaders;
  const revalidated = [];
  const secondClient = createApiClient({
    onRevalidated: result => revalidated.push(result),
    fetchImpl: async (_url, options) => {
      requestHeaders = options.headers;
      return new Promise(resolve => {
        releaseFetch = () => resolve(new Response(
          JSON.stringify({ total_plays: 11 }),
          { headers: { ETag: 'W/"v2"' } },
        ));
      });
    },
    indexedDBImpl
  });

  assert.deepEqual(
    await secondClient.request("summary", params),
    { total_plays: 10 },
  );
  assert.equal(requestHeaders["If-None-Match"], 'W/"v1"');
  releaseFetch();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(revalidated, [{ changed: true, url: "/api/summary?range=all" }]);

  const thirdClient = createApiClient({
    fetchImpl: async () => {
      throw new Error("Fresh IndexedDB data should avoid another request.");
    },
    indexedDBImpl
  });
  assert.deepEqual(
    await thirdClient.request("summary", params),
    { total_plays: 11 },
  );

  let anotherViewerFetched = false;
  const anotherViewerClient = createApiClient({
    fetchImpl: async () => {
      anotherViewerFetched = true;
      return new Response(JSON.stringify({ total_plays: 0 }));
    },
    indexedDBImpl
  });
  assert.deepEqual(
    await anotherViewerClient.request("summary", params),
    { total_plays: 11 },
  );
  assert.equal(anotherViewerFetched, false);
});

test("skipPersistentCache fetches a fresh profile instead of returning stored data", async () => {
  const indexedDBImpl = fakeIndexedDB();
  const profileParams = new URLSearchParams({
    range: "all",
    name: "Rondodasosa"
  });
  const firstClient = createApiClient({
    fetchImpl: async () => new Response(
      JSON.stringify({ top_tracks: [{ title: "ADERALL" }] }),
    ),
    indexedDBImpl
  });
  await firstClient.request("artist-profile", profileParams);

  let fetchCount = 0;
  const secondClient = createApiClient({
    fetchImpl: async () => {
      fetchCount += 1;
      return new Response(
        JSON.stringify({ top_tracks: [{ title: "Eurovision" }] }),
      );
    },
    indexedDBImpl
  });

  assert.deepEqual(
    await secondClient.request(
      "artist-profile",
      profileParams,
      { skipPersistentCache: true },
    ),
    { top_tracks: [{ title: "Eurovision" }] },
  );
  assert.equal(fetchCount, 1);
});
