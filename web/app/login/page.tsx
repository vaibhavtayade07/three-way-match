"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button, Card, Input, Label } from "@/components/ui/primitives";
import { ApiError, api, post } from "@/lib/api";

interface DemoUsers {
  demo_mode: boolean;
  users: { email: string; role: string }[];
  password_hint?: string;
}

export default function LoginPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const demo = useQuery({ queryKey: ["demo-users"], queryFn: () => api<DemoUsers>("/auth/demo-users") });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await post("/auth/login", { email, password });
      await qc.invalidateQueries();
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 h-10 w-10 rounded-xl bg-primary" aria-hidden />
          <h1 className="text-lg font-semibold">Three-Way Match</h1>
          <p className="text-sm text-muted-foreground">Sign in to Matcha, your AP matching agent</p>
        </div>
        <Card className="p-5">
          <form onSubmit={submit} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {error && (
              <p role="alert" className="text-sm text-critical">
                {error}
              </p>
            )}
            <Button type="submit" className="w-full" loading={busy}>
              Sign in
            </Button>
          </form>
        </Card>
        {demo.data?.demo_mode && (
          <Card className="mt-4 p-4 text-xs">
            <p className="mb-2 font-medium">Demo users</p>
            <ul className="space-y-1">
              {demo.data.users.map((u) => (
                <li key={u.email}>
                  <button type="button" className="text-primary hover:underline" onClick={() => setEmail(u.email)}>
                    {u.email}
                  </button>{" "}
                  <span className="text-muted-foreground">({u.role})</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-muted-foreground">Password: {demo.data.password_hint}</p>
          </Card>
        )}
      </div>
    </div>
  );
}
