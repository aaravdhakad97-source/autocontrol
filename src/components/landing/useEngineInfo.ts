"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { EngineStats, PublicModel } from "@/lib/types";

export interface ModelsInfo {
  models: PublicModel[];
  providers: string[];
  mock_mode: boolean;
  catalog: { id: string; name: string; env: string; connected: boolean; website: string }[];
}

/** Small fetch-once hooks for public engine info. Failing quietly is fine on the landing page. */
export function useEngineStats(): EngineStats | null {
  const [stats, setStats] = useState<EngineStats | null>(null);
  useEffect(() => {
    let alive = true;
    api<EngineStats>("/engine/stats")
      .then((s) => alive && setStats(s))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  return stats;
}

export function useModelsInfo(): ModelsInfo | null {
  const [info, setInfo] = useState<ModelsInfo | null>(null);
  useEffect(() => {
    let alive = true;
    api<ModelsInfo>("/engine/models")
      .then((m) => alive && setInfo(m))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  return info;
}
