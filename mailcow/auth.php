<?php
// Recover: nginx auth_request target, run by mailcow's php-fpm.
//
// Reuses mailcow's own session code (cookie name, lifetime, user-agent binding), so a request is allowed exactly when
// the mailcow UI would allow it. Answers 204 with a signed ticket, or 401. The ticket says who is asking, for which
// page, and is good for one minute; only Recover's restore service can check it, with the same key.
// Lives outside the web root and is only reachable through the internal /_recover_auth location.

header('Cache-Control: no-store');

function deny($code = 401) {
  http_response_code($code);
  exit;
}

$key = trim((string)@file_get_contents('/recover/ticket_key'));
if (strlen($key) < 32) deny(500);

$_SERVER['DOCUMENT_ROOT'] = '/web';
require_once '/web/inc/vars.inc.php';
if (file_exists('/web/inc/vars.local.inc.php')) {
  include_once '/web/inc/vars.local.inc.php';
}

// Only a browser session counts; nginx also blanks X-API-Key before calling us.
if (empty($_COOKIE[$SESSION_NAME])) deny();

try {
  $pdo = new PDO($database_type . ":unix_socket=" . $database_sock . ";dbname=" . $database_name,
    $database_user, $database_pass, array(
      PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
      PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
      PDO::ATTR_EMULATE_PREPARES => false,
    ));
} catch (PDOException $e) {
  deny(500);
}

require_once '/web/inc/sessions.inc.php';

$role = $_SESSION['mailcow_cc_role'] ?? '';
$user = $_SESSION['mailcow_cc_username'] ?? '';
$lang = substr(preg_replace('/[^a-z]/', '', strtolower((string)($_SESSION['mailcow_locale'] ?? ''))), 0, 2);
// Set when an administrator or domain admin uses "log in as" for somebody else's mailbox.
$via = empty($_SESSION['dual-login']) ? '' : (string)($_SESSION['dual-login']['role'] ?? 'unknown');

if ($user === '' || !in_array($role, array('admin', 'domainadmin', 'user'), true) ||
    !empty($_SESSION['mailcow_cc_api']) ||
    !empty($_SESSION['pending_tfa_setup']) ||
    !empty($_SESSION['pending_pw_update']) ||
    session_check() !== true) {
  deny();
}

$domains = array();
if ($role === 'admin') {
  $stmt = $pdo->prepare("SELECT 1 FROM `admin` WHERE `username` = :u AND `superadmin` = 1 AND `active` = 1");
  $stmt->execute(array(':u' => $user));
  if (!$stmt->fetch()) deny();
}
elseif ($role === 'domainadmin') {
  $stmt = $pdo->prepare("SELECT 1 FROM `admin` WHERE `username` = :u AND `active` = 1");
  $stmt->execute(array(':u' => $user));
  if (!$stmt->fetch()) deny();
  // Same rule as mailcow's hasDomainAccess(): active assignments to existing domains.
  $stmt = $pdo->prepare("SELECT da.`domain` FROM `domain_admins` da
    JOIN `domain` d ON d.`domain` = da.`domain`
    WHERE da.`username` = :u AND da.`active` = 1 ORDER BY da.`domain`");
  $stmt->execute(array(':u' => $user));
  foreach ($stmt->fetchAll() as $row) $domains[] = strtolower($row['domain']);
}
else {
  $stmt = $pdo->prepare("SELECT `domain` FROM `mailbox` WHERE `username` = :u AND `active` = 1");
  $stmt->execute(array(':u' => $user));
  $row = $stmt->fetch();
  if (!$row) deny();
  $domains[] = strtolower($row['domain']);
}
session_write_close();

$b64 = fn($s) => rtrim(strtr(base64_encode($s), '+/', '-_'), '=');
$body = $b64(json_encode(array(
  'user' => strtolower($user), 'role' => $role, 'domains' => $domains, 'lang' => $lang, 'via' => $via, 'exp' => time() + 60,
  'method' => (string)($_SERVER['RECOVER_METHOD'] ?? ''),
  'path' => (string)strtok((string)($_SERVER['RECOVER_URI'] ?? ''), '?'),
), JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES));
header('X-Recover-Ticket: ' . $body . '.' . $b64(hash_hmac('sha256', $body, $key, true)));
http_response_code(204);
