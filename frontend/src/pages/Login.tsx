import qrcode from "qrcode-generator";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, Form, type Me } from "../core";

export default function Login({ me, done, out }: { me?: Me; done: () => void; out: () => void }) {
  const { t, i18n } = useTranslation(); const [setup, setSetup] = useState<{ secret: string; uri: string }>(); const [err, setErr] = useState("");
  const step = me?.pending;
  useEffect(() => { if (step === "mfa_setup") api("/auth/mfa/setup", {}).then(setSetup, (e) => setErr(e.message)); }, [step]);
  const qr = useMemo(() => { if (!setup) return ""; const q = qrcode(0, "M"); q.addData(setup.uri); q.make(); return "data:image/svg+xml;utf8," + encodeURIComponent(q.createSvgTag({ scalable: true })); }, [setup]);
  return (
    <main className="login card">
      <div className="row"><img className="logo" src="/logo.svg" alt="" /><div><h1 style={{ margin: 0 }}>{t("app")}</h1><span className="muted">{t("dept")}</span></div></div>
      <p style={{ textAlign: "right", margin: "6px 0" }}><button lang={i18n.language === "hi" ? "en" : "hi"} onClick={() => i18n.changeLanguage(i18n.language === "hi" ? "en" : "hi")}>{i18n.language === "hi" ? "English" : "हिंदी"}</button></p>
      {err && <p className="msg bad">{err}</p>}
      {!step && <Form key="a" label={t("signin")} done={done} submit={(v) => api("/auth/login", v)} fields={[{ k: "username", label: t("username"), required: true }, { k: "password", label: t("password"), type: "password", required: true }]} />}
      {step === "mfa_setup" && setup && <><p>{t("mfaSetup")}</p><img src={qr} width={190} height={190} alt="QR" /><p><code>{setup.secret}</code></p></>}
      {(step === "mfa" || step === "mfa_setup") && <><p>{t("mfaTitle")}</p><Form key="b" label={t("verify")} done={done} submit={(v) => api("/auth/mfa/verify", v)} fields={[{ k: "code", label: t("code"), required: true }]} /></>}
      {step === "password" && <><p>{t("changePassword")}</p><Form key="c" label={t("save")} done={done} submit={(v) => api("/auth/password", v)} fields={[{ k: "current", label: t("currentPassword"), type: "password", required: true }, { k: "new", label: t("newPassword"), type: "password", required: true, help: t("pwRule") }]} /></>}
      {step && <p><button className="link" onClick={async () => { await api("/auth/logout", {}).catch(() => undefined); out(); }}>{t("signout")}</button></p>}
    </main>
  );
}
