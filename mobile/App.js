import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, BackHandler, Platform, Pressable, StatusBar, StyleSheet, Text, useColorScheme, View } from "react-native";
import { Directory, File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import * as SystemUI from "expo-system-ui";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { WebView } from "react-native-webview";
import { inWorkspace, parseWorkspace, workspaceMessage } from "./workspace";

const workspace = parseWorkspace(process.env.EXPO_PUBLIC_WORKSPACE_URL);
const source = workspace ? { uri: workspace.href } : null;
const palettes = {
  light: { paper: "#f5f5ef", ink: "#20211d", muted: "#63655d", gold: "#f3c750", brass: "#80601a" },
  dark: { paper: "#141613", ink: "#eff0e8", muted: "#b4b8ab", gold: "#f4c75a", brass: "#efca76" }
};
const messages = {
  en: {
    loading: "Opening the workspace", unavailable: "Workspace unavailable", address: "Check the workspace address",
    connection: "Check your connection. For a local workspace, connect to the same network as the computer running Particulars.",
    configuration: "Set EXPO_PUBLIC_WORKSPACE_URL to the HTTP or HTTPS address of your workspace and restart Expo.",
    retry: "Try again", sharingUnavailable: "Sharing unavailable", browserDownload: "Open the workspace in your browser to download the dossier.",
    share: "Share evidence dossier", shareFailed: "Could not share the dossier", retryShare: "Open the export page and try again."
  },
  es: {
    loading: "Abriendo el espacio de trabajo", unavailable: "Espacio de trabajo no disponible", address: "Verifica la dirección del espacio de trabajo",
    connection: "Revisa tu conexión. Si el espacio es local, conecta tu teléfono a la misma red que la computadora donde se ejecuta Particulars.",
    configuration: "Configura EXPO_PUBLIC_WORKSPACE_URL con la dirección HTTP o HTTPS del espacio de trabajo y reinicia Expo.",
    retry: "Volver a intentar", sharingUnavailable: "No se puede compartir", browserDownload: "Abre el espacio de trabajo en tu navegador para descargar el expediente.",
    share: "Compartir expediente", shareFailed: "No se pudo compartir el expediente", retryShare: "Abre la página de exportación y vuelve a intentarlo."
  },
  fr: {
    loading: "Ouverture de l’espace de travail", unavailable: "Espace de travail inaccessible", address: "Vérifiez l’adresse de l’espace de travail",
    connection: "Vérifiez votre connexion. Pour ouvrir un espace de travail local, connectez votre téléphone au même réseau que l’ordinateur qui exécute Particulars.",
    configuration: "Réglez EXPO_PUBLIC_WORKSPACE_URL sur l’adresse HTTP ou HTTPS de votre espace de travail, puis redémarrez Expo.",
    retry: "Réessayer", sharingUnavailable: "Partage indisponible", browserDownload: "Ouvrez l’espace de travail dans votre navigateur pour télécharger le dossier.",
    share: "Partager le dossier de pièces justificatives", shareFailed: "Échec du partage du dossier", retryShare: "Ouvrez la page d’exportation et réessayez."
  }
};

function savedPreferences() {
  try {
    const file = new File(Paths.document, "display-preferences.json");
    const saved = file.exists && workspaceMessage(file.textSync());
    return saved?.type === "preferences" ? saved : null;
  } catch {
    return null;
  }
}

async function shareDossier({ format, content }, labels, theme) {
  if (!(await Sharing.isAvailableAsync())) {
    Alert.alert(labels.sharingUnavailable, labels.browserDownload, undefined, { userInterfaceStyle: theme });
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
    dialogTitle: labels.share,
    mimeType: format === "json" ? "application/json" : "text/csv",
    UTI: format === "json" ? "public.json" : "public.comma-separated-values-text"
  });
}

function Recovery({ retry, labels, palette }) {
  return (
    <View style={styles.recovery}>
      <Text accessibilityRole="header" style={[styles.heading, { color: palette.ink }]}>{retry ? labels.unavailable : labels.address}</Text>
      <Text style={[styles.detail, { color: palette.muted }]}>{retry ? labels.connection : labels.configuration}</Text>
      {retry && <Pressable accessibilityRole="button" style={[styles.retry, { backgroundColor: palette.gold }]} onPress={retry}>
        <Text style={styles.retryLabel}>{labels.retry}</Text>
      </Pressable>}
    </View>
  );
}

function Workspace({ labels, palette, theme, onPreferences }) {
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

  if (!workspace) return <Recovery labels={labels} palette={palette} />;
  if (failed) return <Recovery labels={labels} palette={palette} retry={() => {
    canGoBack.current = false;
    setCurrentSource({ uri: lastPage.current });
    setFailed(false);
  }} />;

  return <WebView
    ref={web}
    source={currentSource}
    style={[styles.web, { backgroundColor: palette.paper }]}
    containerStyle={{ backgroundColor: palette.paper }}
    startInLoadingState
    renderLoading={() => <View style={[StyleSheet.absoluteFill, styles.loading, { backgroundColor: palette.paper }]}>
      <ActivityIndicator accessible={false} color={palette.brass} />
      <Text accessibilityLiveRegion="polite" style={[styles.loadingLabel, { color: palette.muted }]}>{labels.loading}</Text>
    </View>}
    allowsBackForwardNavigationGestures
    contentInsetAdjustmentBehavior="never"
    originWhitelist={["*"]}
    onShouldStartLoadWithRequest={({ url }) => inWorkspace(url, workspace)}
    onOpenWindow={({ nativeEvent: { targetUrl } }) => {
      // A full citation opens in a separate tab on desktop. Keep the same
      // on-device workspace and native Back history when opened on a phone.
      if (inWorkspace(targetUrl, workspace)) {
        web.current?.injectJavaScript(`window.location.assign(${JSON.stringify(targetUrl)}); true;`);
      }
    }}
    onNavigationStateChange={({ url, canGoBack: back }) => {
      if (inWorkspace(url, workspace)) lastPage.current = url;
      canGoBack.current = back;
    }}
    onError={() => setFailed(true)}
    onContentProcessDidTerminate={() => web.current?.reload()}
    onRenderProcessGone={() => setFailed(true)}
    onMessage={async ({ nativeEvent }) => {
      if (!inWorkspace(nativeEvent.url, workspace)) return;
      const message = workspaceMessage(nativeEvent.data);
      if (!message) return;
      if (message.type === "preferences") {
        onPreferences(message);
        return;
      }
      if (sharing.current) return;
      sharing.current = true;
      try { await shareDossier(message, labels, theme); }
      catch { Alert.alert(labels.shareFailed, labels.retryShare, undefined, { userInterfaceStyle: theme }); }
      finally { sharing.current = false; }
    }}
  />;
}

export default function App() {
  const [preferences, setPreferences] = useState(savedPreferences);
  const systemTheme = useColorScheme();
  const theme = preferences?.theme ?? (systemTheme === "dark" ? "dark" : "light");
  const deviceLanguage = Intl.DateTimeFormat().resolvedOptions().locale.split("-")[0];
  const language = preferences?.language ?? (Object.hasOwn(messages, deviceLanguage) ? deviceLanguage : "en");
  const palette = palettes[theme];
  useEffect(() => {
    SystemUI.setBackgroundColorAsync(palette.paper).catch(() => {});
  }, [palette.paper]);
  function onPreferences(next) {
    if (preferences?.theme === next.theme && preferences?.language === next.language) return;
    setPreferences(next);
    try {
      const file = new File(Paths.document, "display-preferences.json");
      if (!file.exists) file.create();
      file.writeSync(JSON.stringify(next));
    } catch { /* The current session can still use the selected preferences. */ }
  }
  return <SafeAreaProvider>
    <SafeAreaView accessibilityLanguage={language} style={[styles.frame, { backgroundColor: palette.paper }]}>
      <StatusBar barStyle={theme === "dark" ? "light-content" : "dark-content"} />
      <Workspace labels={messages[language]} palette={palette} theme={theme} onPreferences={onPreferences} />
    </SafeAreaView>
  </SafeAreaProvider>;
}

const styles = StyleSheet.create({
  frame: { flex: 1 },
  web: { flex: 1 },
  loading: { alignItems: "center", justifyContent: "center" },
  loadingLabel: { marginTop: 12, fontSize: 15, fontWeight: "500" },
  recovery: { flex: 1, justifyContent: "center", alignItems: "flex-start", padding: 28 },
  heading: { fontSize: 27, fontWeight: "600", letterSpacing: -0.8 },
  detail: { marginVertical: 14, fontSize: 16, lineHeight: 24 },
  retry: { paddingHorizontal: 20, paddingVertical: 13, borderRadius: 11 },
  retryLabel: { fontSize: 16, fontWeight: "600", color: "#20211d" }
});
