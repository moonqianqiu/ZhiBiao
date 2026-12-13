import { useCallback, useEffect, useState } from "react";
import { api, type Tender } from "./api";

export function useTender(id: string | undefined) {
  const [tender, setTender] = useState<Tender | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!id) return;
    let alive = true;
    api
      .get(id)
      .then((t) => alive && setTender(t))
      .catch((e) => alive && setError((e as Error).message));
    return () => {
      alive = false;
    };
  }, [id, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);

  return { tender, error, reload };
}
