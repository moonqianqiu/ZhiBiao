import { useEffect, useRef, useState } from "react";
import type { Job } from "./api";

/** 订阅任务进度：优先 SSE，断线自动退回 2 秒轮询。 */
export function useJob(jobId: string | null, onDone?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: number | undefined;
    let source: EventSource | null = null;

    const apply = (next: Job) => {
      if (stopped) return;
      setJob(next);
      if (next.status === "done" || next.status === "failed" || next.status === "cancelled") {
        stopped = true;
        window.clearTimeout(timer);
        source?.close();
        doneRef.current?.(next);
      }
    };

    source = new EventSource(`/api/jobs/${jobId}/events`);
    source.onmessage = (event) => {
      try {
        apply(JSON.parse(event.data) as Job);
      } catch {
        /* 忽略半包 */
      }
    };
    source.onerror = () => {
      source.close();
      const poll = async () => {
        if (stopped) return;
        try {
          const res = await fetch(`/api/jobs/${jobId}`);
          if (res.ok) apply((await res.json()) as Job);
        } catch {
          /* 下次再试 */
        }
        if (!stopped) timer = window.setTimeout(poll, 2000);
      };
      poll();
    };

    return () => {
      stopped = true;
      source.close();
      window.clearTimeout(timer);
    };
  }, [jobId]);

  return job;
}
