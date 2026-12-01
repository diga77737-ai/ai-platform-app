import AgentChatWorkspace from "./AgentChatWorkspace";
import AuthGate from "./AuthGate";

export default function HomePage() {
  return (
    <AuthGate>
      <AgentChatWorkspace lang="ar" />
    </AuthGate>
  );
}
