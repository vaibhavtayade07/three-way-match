"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "./api";
import type { AgentProfile, User } from "./types";

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => api<{ user: User; demo_mode: boolean }>("/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function useAgent() {
  return useQuery({ queryKey: ["agent"], queryFn: () => api<AgentProfile>("/agent"), staleTime: 30_000 });
}
