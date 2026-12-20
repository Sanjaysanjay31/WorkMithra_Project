import { ui, useUiLanguage, localMessage } from '@/lib/ui';
import { useState } from 'react';
import { Platform, Share, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Certificate, message } from '@/lib/learning';

function escapeHtml(value: string) {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function courseName(c: Certificate) {
  return c.title === c.skill ? c.title : c.title + ' · ' + c.skill;
}

async function download(c: Certificate) {
  const file = 'WorkMithra-' + c.id + '.html';
  const html = `<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>WorkMithra | Certificate of completion</title>
    <style>@page{size:landscape}body{text-align:center;color:#30204d;font:18px Georgia,serif;
    margin:4%;padding:6%;border:7px double #6f42c1;overflow-wrap:anywhere}
    b{color:#6f42c1;font: bold 16px sans-serif;letter-spacing:4px}
    h1{font-weight:normal}h2{font-size:2em;color:#573597}hr{width:20%;border:1px solid #be9141}
    footer{margin-top:36px;font:13px sans-serif}</style>
    <body><b>WORK MITHRA</b><h1>Certificate of Completion</h1><hr>
    <p>Awarded to</p><h2>${escapeHtml(c.name)}</h2>for successfully completing
    <h3>${escapeHtml(courseName(c))}</h3>
    <p>Score ${c.score}/5 (${c.score * 20}%) &middot; Completed ${c.date}</p>
    <footer>Certificate ID &middot; ${c.id}</footer></body></html>`;
  if (Platform.OS === 'web') {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }));
    a.download = file;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    return 'Open the HTML file to print or save as PDF.';
  }
  const fs = await import('expo-file-system/legacy');
  if (Platform.OS === 'android') {
    const saf = fs.StorageAccessFramework;
    const folder = await saf.requestDirectoryPermissionsAsync();
    if (!folder.granted) return 'Choose a folder to save your certificate.';
    const uri = await saf.createFileAsync(folder.directoryUri, file, 'text/html');
    await fs.writeAsStringAsync(uri, html);
    return 'Certificate saved in the selected folder.';
  }
  const url = fs.cacheDirectory + file;
  await fs.writeAsStringAsync(url, html);
  await Share.share({ url });
  return '';
}

export default function Award({ certificate: c }: { certificate: Certificate }) {
  useUiLanguage();
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  return <View style={styles.border}>
    <Text style={styles.brand}>WORK MITHRA</Text>
    <Text style={styles.title}>{ui("Certificate of Completion")}</Text>
    <Text>{ui("Awarded to")}</Text>
    <Text style={styles.title}>{c.name}</Text>
    <Text style={styles.center}>{ui("for successfully completing")}</Text>
    <Text style={styles.course}>{courseName(c)}</Text>
    <Text>{ui("Completed")} {c.date} · {c.score}/5 ({c.score * 20}%)</Text>
    <Text selectable style={styles.id}>{ui("ID")} {c.id}</Text>
    <TouchableOpacity accessibilityRole="button" disabled={busy} onPress={async () => {
      setBusy(true);
      try { setStatus(await download(c)); } catch (error) { setStatus(message(error)); }
      finally { setBusy(false); }
    }}><Text style={styles.action}>{busy ? ui("Saving…") : ui("Download certificate")}</Text></TouchableOpacity>
    {!!status && <Text style={styles.center}>{localMessage(status)}</Text>}
  </View>;
}

const styles = StyleSheet.create({
  border: { backgroundColor: '#fff', borderWidth: 2, borderColor: '#c5a359', alignItems: 'center', padding: 18, gap: 12, borderRadius: 14 },
  course: { textAlign: 'center', fontWeight: '700', fontSize: 17, color: '#573597' },
  center: { textAlign: 'center' },
  brand: { color: '#6F42C1', fontWeight: '900', letterSpacing: 3 },
  title: { textAlign: 'center', fontSize: 22, color: '#33214f', fontWeight: '700' },
  id: { color: '#615970', fontSize: 11, textAlign: 'center' },
  action: { color: '#6F42C1', fontWeight: '800', padding: 10 },
});
