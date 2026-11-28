const fs = require('node:fs');
const path = require('node:path');
const QRCode = require('qrcode');

const GROUP_CACHE_TTL_MS = 10 * 60 * 1000;

function normalizeJid(jid) {
  if (!jid || typeof jid !== 'string') return '';
  const [userPart, serverPart] = jid.split('@');
  if (!userPart || !serverPart) return jid;
  const cleanUser = userPart.split(':')[0];
  return `${cleanUser}@${serverPart}`;
}

function getJidUserPart(jid) {
  if (!jid || typeof jid !== 'string') return '';
  return jid.split('@')[0].split(':')[0];
}

function unwrapMessage(msgContent) {
  let curr = msgContent;
  for (let i = 0; i < 4 && curr; i++) {
    if (curr.ephemeralMessage?.message) {
      curr = curr.ephemeralMessage.message;
    } else if (curr.viewOnceMessage?.message) {
      curr = curr.viewOnceMessage.message;
    } else if (curr.viewOnceMessageV2?.message) {
      curr = curr.viewOnceMessageV2.message;
    } else if (curr.documentWithCaptionMessage?.message) {
      curr = curr.documentWithCaptionMessage.message;
    } else {
      break;
    }
  }
  return curr;
}

function extractContextInfo(msgContent) {
  const unwrapped = unwrapMessage(msgContent);
  if (!unwrapped || typeof unwrapped !== 'object') return null;
  const candidates = [
    unwrapped.extendedTextMessage,
    unwrapped.imageMessage,
    unwrapped.videoMessage,
    unwrapped.audioMessage,
    unwrapped.documentMessage,
    unwrapped.stickerMessage,
    unwrapped.buttonsResponseMessage,
    unwrapped.listResponseMessage,
  ];
  for (const part of candidates) {
    if (part && part.contextInfo) {
      return part.contextInfo;
    }
  }
  return null;
}

function createWhatsAppService({ userDataDir, onStatus, onAlert }) {
  const authDir = path.join(userDataDir, 'wa-auth');
  const groupNameCache = new Map();

  let sock = null;
  let manualDisconnect = false;
  let reconnectTimer = null;
  let isConnecting = false;
  let statusState = { status: 'disconnected' };

  function emitStatus(next) {
    statusState = next;
    if (typeof onStatus === 'function') {
      onStatus(next);
    }
  }

  function hasSavedCreds() {
    try {
      return fs.existsSync(path.join(authDir, 'creds.json'));
    } catch {
      return false;
    }
  }

  async function resolveGroupName(activeSock, groupJid) {
    const cached = groupNameCache.get(groupJid);
    if (cached && Date.now() - cached.ts < GROUP_CACHE_TTL_MS) {
      return cached.name;
    }
    try {
      const meta = await activeSock.groupMetadata(groupJid);
      const name = meta?.subject || 'WhatsApp 群組';
      groupNameCache.set(groupJid, { name, ts: Date.now() });
      return name;
    } catch {
      return 'WhatsApp 群組';
    }
  }

  function clearReconnectTimer() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  async function connect() {
    if (isConnecting) return statusState;
    if (sock && statusState.status === 'connected') return statusState;

    isConnecting = true;
    manualDisconnect = false;
    clearReconnectTimer();
    emitStatus({ status: 'connecting' });

    try {
      const baileys = await import('@whiskeysockets/baileys');
      const makeWASocket = baileys.default || baileys.makeWASocket;
      const { DisconnectReason, fetchLatestBaileysVersion, useMultiFileAuthState } = baileys;

      fs.mkdirSync(authDir, { recursive: true });
      const { state, saveCreds } = await useMultiFileAuthState(authDir);
      const { version } = await fetchLatestBaileysVersion();

      const activeSock = makeWASocket({
        version,
        auth: state,
        printQRInTerminal: false,
        syncFullHistory: false,
        markOnlineOnConnect: false,
      });

      sock = activeSock;
      activeSock.ev.on('creds.update', saveCreds);

      activeSock.ev.on('connection.update', async (update) => {
        if (sock !== activeSock) return;
        const { connection, lastDisconnect, qr } = update;

        if (qr) {
          try {
            const qrDataUrl = await QRCode.toDataURL(qr, { width: 220, margin: 1 });
            emitStatus({ status: 'qr', qrDataUrl });
          } catch (err) {
            emitStatus({
              status: 'disconnected',
              error: err instanceof Error ? err.message : 'QR Code 生成失敗',
            });
          }
        }

        if (connection === 'open') {
          const accountName = activeSock.user?.name || getJidUserPart(activeSock.user?.id || '');
          emitStatus({ status: 'connected', accountName });
        }

        if (connection === 'close') {
          const statusCode = lastDisconnect?.error?.output?.statusCode;
          const isLoggedOut = statusCode === DisconnectReason.loggedOut;
          sock = null;

          if (manualDisconnect || isLoggedOut) {
            if (isLoggedOut) {
              try {
                fs.rmSync(authDir, { recursive: true, force: true });
              } catch {
                // ignore cleanup error
              }
            }
            emitStatus({ status: 'disconnected' });
            return;
          }

          emitStatus({ status: 'connecting' });
          clearReconnectTimer();
          reconnectTimer = setTimeout(() => {
            reconnectTimer = null;
            connect().catch(() => {});
          }, 3000);
        }
      });

      activeSock.ev.on('messages.upsert', async ({ messages, type }) => {
        if (type !== 'notify' || !Array.isArray(messages)) return;

        const myJid = normalizeJid(activeSock.user?.id || '');
        const myLid = normalizeJid(activeSock.user?.lid || '');
        const myIdentifiers = new Set([myJid, myLid].filter(Boolean));
        const myUserParts = new Set([getJidUserPart(myJid), getJidUserPart(myLid)].filter(Boolean));

        const isMe = (jid) => {
          if (!jid) return false;
          const norm = normalizeJid(jid);
          if (myIdentifiers.has(norm)) return true;
          const userPart = getJidUserPart(norm);
          return Boolean(userPart && myUserParts.has(userPart));
        };

        for (const msg of messages) {
          if (!msg?.key || !msg.message) continue;
          if (msg.key.fromMe) continue;

          const remoteJid = msg.key.remoteJid || '';
          if (!remoteJid || remoteJid === 'status@broadcast' || remoteJid.endsWith('@newsletter')) {
            continue;
          }

          const isGroup = remoteJid.endsWith('@g.us');
          const senderJid = isGroup ? msg.key.participant || '' : remoteJid;
          const sender = (msg.pushName || getJidUserPart(senderJid) || '未知聯絡人').trim();
          const msgId = msg.key.id || `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

          if (!isGroup) {
            if (typeof onAlert === 'function') {
              onAlert({
                id: msgId,
                type: 'dm',
                sender,
                ts: Date.now(),
              });
            }
            continue;
          }

          const ctxInfo = extractContextInfo(msg.message);
          if (!ctxInfo) continue;

          const mentionedList = Array.isArray(ctxInfo.mentionedJid) ? ctxInfo.mentionedJid : [];
          const isMentioned = mentionedList.some((jid) => isMe(jid));
          const isReplyToMe = Boolean(ctxInfo.participant && isMe(ctxInfo.participant));

          if (!isMentioned && !isReplyToMe) continue;

          const groupName = await resolveGroupName(activeSock, remoteJid);
          if (typeof onAlert === 'function') {
            onAlert({
              id: msgId,
              type: isMentioned ? 'group_mention' : 'group_reply',
              sender,
              group_name: groupName,
              ts: Date.now(),
            });
          }
        }
      });

      return statusState;
    } catch (err) {
      sock = null;
      const errMsg = err instanceof Error ? err.message : String(err);
      emitStatus({ status: 'disconnected', error: errMsg });
      return statusState;
    } finally {
      isConnecting = false;
    }
  }

  async function disconnect() {
    manualDisconnect = true;
    clearReconnectTimer();
    const activeSock = sock;
    sock = null;

    if (activeSock) {
      try {
        await activeSock.logout();
      } catch {
        try {
          activeSock.end(undefined);
        } catch {
          // ignore close error
        }
      }
    }

    try {
      fs.rmSync(authDir, { recursive: true, force: true });
    } catch {
      // ignore cleanup error
    }
    emitStatus({ status: 'disconnected' });
    return statusState;
  }

  function stop() {
    manualDisconnect = true;
    clearReconnectTimer();
    if (sock) {
      try {
        sock.end(undefined);
      } catch {
        // ignore close error
      }
      sock = null;
    }
  }

  function autoConnectIfLinked() {
    if (hasSavedCreds()) {
      connect().catch(() => {});
    }
  }

  return {
    connect,
    disconnect,
    stop,
    autoConnectIfLinked,
    getStatus: () => statusState,
  };
}

module.exports = { createWhatsAppService };
