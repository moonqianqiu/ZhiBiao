import { createContext, useContext } from "react";
import type { User } from "./api";

const AuthContext = createContext<User | null>(null);

export const AuthProvider = AuthContext.Provider;

export function useAuth(): User {
  const user = useContext(AuthContext);
  if (!user) {
    // 正常运行时 App 会在登录后包一层 AuthProvider；兜底给最小只读身份，避免页面空白
    return {
      id: "",
      username: "",
      display_name: "",
      role: "viewer",
      role_label: "只读访客",
      is_active: true,
      created_at: null,
      last_login_at: null,
    };
  }
  return user;
}

export function useRole() {
  const user = useAuth();
  return {
    user,
    isAdmin: user.role === "admin",
    isEditor: user.role === "editor",
    isViewer: user.role === "viewer",
    canWrite: user.role !== "viewer",
    canSeeProfileAndTemplates: user.role !== "viewer",
    canSeeMonitor: user.role === "admin",
    canSeeApiDocs: user.role === "admin",
  };
}