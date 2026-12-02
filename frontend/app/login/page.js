"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "../components/AuthProvider";
import AuthShell, { AuthButton, AuthField } from "../components/AuthShell";
import { toast } from "sonner";

function readNextPath() {
  if (typeof window === "undefined") return null;
  const next = new URLSearchParams(window.location.search).get("next");
  if (next && next.startsWith("/") && !next.startsWith("//")) return next;
  return null;
}

function resolvePostLoginPath(user) {
  const next = readNextPath();
  const isAdmin = user?.role === "admin";

  if (next) {
    const nextIsAdminRoute = next === "/admin" || next.startsWith("/admin/");
    if (nextIsAdminRoute === isAdmin) return next;
  }

  return isAdmin ? "/admin/dashboard" : "/";
}

export default function LoginPage() {
  const { user, loading, login } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!loading && user) {
      router.replace(resolvePostLoginPath(user));
    }
  }, [loading, user, router]);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSubmitting(true);

    try {
      const loggedInUser = await login({ email, password });
      const welcome =
        loggedInUser?.role === "admin"
          ? "Signed in as Administrator"
          : `Welcome back, ${loggedInUser?.name ? loggedInUser.name.split(" ")[0] : "Patient"}!`;
      toast.success(welcome, { id: "auth-login" });
      router.replace(resolvePostLoginPath(loggedInUser));
    } catch (err) {
      const msg = err.message || "Invalid email or password";
      setError(msg);
      toast.error(msg, { id: "auth-login-error" });
    } finally {
      setSubmitting(false);
    }
  }

  if (loading || user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted">
        Checking session
      </div>
    );
  }

  return (
    <AuthShell
      title="Sign in"
      subtitle="Access your City Care Hospital patient portal and voice receptionist"
    >
      <form className="mt-6 space-y-4" onSubmit={handleSubmit}>
        <AuthField
          id="email"
          label="Email"
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          autoComplete="email"
          placeholder="you@example.com"
        />
        <AuthField
          id="password"
          label="Password"
          type="password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="current-password"
          placeholder="Password"
        />

        {error && (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </p>
        )}

        <AuthButton loading={submitting}>Log in</AuthButton>
      </form>

      <p className="mt-6 text-center text-sm text-muted">
        New patient?{" "}
        <Link href="/signup" className="font-medium text-accent hover:underline">
          Create an account
        </Link>
      </p>
    </AuthShell>
  );
}
