import { useCallback, useEffect, useState } from "react";
import type { Snapshot } from "./types";

export type Load = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; data: Snapshot };

export function useSnapshot(url = "./snapshot.json"): Load & { retry: () => void } {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((a) => a + 1), []);

  useEffect(() => {
    let live = true;
    setLoad({ state: "loading" });
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`The results file answered ${r.status}.`);
        return r.json() as Promise<Snapshot>;
      })
      .then((data) => live && setLoad({ state: "ready", data }))
      .catch((e: Error) => live && setLoad({ state: "error", message: e.message || "The results file could not be read." }));
    return () => {
      live = false;
    };
  }, [url, attempt]);

  return { ...load, retry };
}
