"use client";

import { useState, Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useAuth, RATE_LIMITED, UNREACHABLE } from "@/lib/auth";
import { useLanguage } from "@/i18n/LanguageProvider";
import styles from "./page.module.css";
import { safeRedirectPath } from "@/lib/utils";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { t } = useLanguage();
  const { login, isLoading, isAuthenticated, isTutor, isAdmin } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const callbackUrl = safeRedirectPath(searchParams.get("callbackUrl"), "/dashboard");
  const sessionExpired = searchParams.get("reason") === "session";

  // Redirect based on role after login
  useEffect(() => {
    if (isAuthenticated && !isLoading && !sessionExpired) {
      if (isAdmin) {
        router.push("/admin");
      } else if (isTutor) {
        router.push("/tutor");
      } else {
        router.push(callbackUrl.startsWith("/admin") ? "/dashboard" : callbackUrl);
      }
    }
  }, [isAuthenticated, isLoading, isAdmin, isTutor, router, callbackUrl, sessionExpired]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      await login(email, password);
      // Redirect is handled by useEffect above
    } catch (err) {
      // Throttled or offline reads as the edge's problem, not the visitor's.
      const message =
        err instanceof Error && err.message === RATE_LIMITED
          ? t("auth.errors.tooMany")
          : err instanceof Error && err.message === UNREACHABLE
            ? t("auth.errors.offline")
            : err instanceof Error
              ? err.message
              : t("auth.login.failed");
      setError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className={styles.container}>
      <div className={styles.card}>
        <div className={styles.header}>
          <h1>{t("auth.login.title")}</h1>
          <p>{t("auth.login.subtitle")}</p>
        </div>

        {error && <div className={styles.error}>{error}</div>}

        <form onSubmit={handleSubmit} className={styles.form}>
          <div className={styles.field}>
            <label htmlFor="email">{t("auth.email")}</label>
            <input
              id="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoComplete="email"
              disabled={isSubmitting}
            />
          </div>

          <div className={styles.field}>
            <label htmlFor="password">{t("auth.password")}</label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              autoComplete="current-password"
              disabled={isSubmitting}
            />
          </div>

          <button type="submit" className={styles.submitBtn} disabled={isSubmitting || isLoading}>
            {isSubmitting ? t("auth.login.signingIn") : t("auth.login.submit")}
          </button>
        </form>

        <div className={styles.footer}>
          <p>
            {t("auth.login.noAccount")}{" "}
            <Link href={`/auth/register?callbackUrl=${encodeURIComponent(callbackUrl)}`}>
              {t("auth.login.signup")}
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className={styles.loading}>Loading...</div>}>
      <LoginForm />
    </Suspense>
  );
}