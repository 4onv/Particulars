import React, { useEffect, useRef, useState } from "react";
import { Alert, BackHandler, Platform, Pressable, StatusBar, StyleSheet, Text, View } from "react-native";
import { Directory, File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { WebView } from "react-native-webview";
import { dossierMessage, inWorkspace, parseWorkspace } from "./workspace";

const workspace = parseWorkspace(process.env.EXPO_PUBLIC_WORKSPACE_URL);
const source = workspace ? { uri: workspace.href } : null;
const paper = "#f5f5ef";

async function shareDossier({ format, content }) {
  if (!(await Sharing.isAvailableAsync())) {
    Alert.alert("Sharing unavailable", "Open the workspace in your browser to download the dossier.");
    return;
  }
  const dir = new Directory(Paths.cache, "dossier-exports");
  dir.create({ idempotent: true });
  // Android share targets can read the URI after the sheet closes.
  const yesterday = Date.now() - 24 * 60 * 60 * 1000;
  for (const previous of dir.list()) {
    if (previous instanceof File && previous.modificationTime && previous.modificationTime < yesterday) previous.delete();
  }
  const file = new File(dir, `particulars-${Date.now()}.${format}`);
  file.create();
  await file.write(content);
  await Sharing.shareAsync(file.uri, {
    dialogTitle: "Share evidence dossier",
    mimeType: format === "json" ? "application/json" : "text/csv",
    UTI: format === "json" ? "public.json" : "public.comma-separated-values-text"
  });
}

function Recovery({ retry }) {
  return (
    <View style={styles.recovery}>
      <Text accessibilityRole="header" style={styles.heading}>{retry ? "Workspace unavailable" : "Check the workspace address"}</Text>
      <Text style={styles.detail}>{retry
        ? "Check your connection. For a local workspace, connect to the same network as the computer running Particulars."
        : "Set EXPO_PUBLIC_WORKSPACE_URL to the HTTP or HTTPS address of your workspace and restart Expo."}</Text>
      {retry && <Pressable accessibilityRole="button" style={styles.retry} onPress={retry}>
        <Text style={styles.retryLabel}>Try again</Text>
      </Pressable>}
    </View>
  );
}

function Workspace() {
  const web = useRef(null);
  const canGoBack = useRef(false);
  const sharing = useRef(false);
  const [failed, setFailed] = useState(false);
  const [currentSource, setCurrentSource] = useState(source);
  const lastPage = useRef(workspace?.href);

  useEffect(() => {
    if (Platform.OS !== "android") return;
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => {
      if (!canGoBack.current || !web.current) return false;
      web.current.goBack();
      return true;
    });
    return () => subscription.remove();
  }, []);

  if (!workspace) return <Recovery />;
  if (failed) return <Recovery retry={() => {
    canGoBack.current = false;
    setCurrentSource({ uri: lastPage.current });
    setFailed(false);
  }} />;

  return <WebView
    ref={web}
    source={currentSource}
    style={styles.web}
    allowsBackForwardNavigationGestures
    contentInsetAdjustmentBehavior="never"
    originWhitelist={["*"]}
    onShouldStartLoadWithRequest={({ url }) => inWorkspace(url, workspace)}
    onNavigationStateChange={({ url, canGoBack: back }) => {
      if (inWorkspace(url, workspace)) lastPage.current = url;
      canGoBack.current = back;
    }}
    onError={() => setFailed(true)}
    onContentProcessDidTerminate={() => web.current?.reload()}
    onRenderProcessGone={() => setFailed(true)}
    onMessage={async ({ nativeEvent }) => {
      if (!inWorkspace(nativeEvent.url, workspace) || sharing.current) return;
      const dossier = dossierMessage(nativeEvent.data);
      if (!dossier) return;
      sharing.current = true;
      try { await shareDossier(dossier); }
      catch { Alert.alert("Could not share the dossier", "Open the export page and try again."); }
      finally { sharing.current = false; }
    }}
  />;
}

export default function App() {
  return <SafeAreaProvider>
    <SafeAreaView style={styles.frame}>
      <StatusBar barStyle="dark-content" />
      <Workspace />
    </SafeAreaView>
  </SafeAreaProvider>;
}

const styles = StyleSheet.create({
  frame: { flex: 1, backgroundColor: paper },
  web: { flex: 1, backgroundColor: paper },
  recovery: { flex: 1, justifyContent: "center", alignItems: "flex-start", padding: 28 },
  heading: { fontSize: 27, fontWeight: "600", color: "#20211d", letterSpacing: -0.8 },
  detail: { marginVertical: 14, fontSize: 16, lineHeight: 24, color: "#63655d" },
  retry: { backgroundColor: "#f3c750", paddingHorizontal: 20, paddingVertical: 13, borderRadius: 11 },
  retryLabel: { fontSize: 16, fontWeight: "600", color: "#20211d" }
});
