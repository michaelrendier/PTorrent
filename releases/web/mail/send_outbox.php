<?php
/*
 * PTorrent mailer: sends ONE queued outbox message through PHP's mail(), which hands it to the system sendmail (php.ini `sendmail_path`,
 * default "/usr/sbin/sendmail -t -i"). Cody 2026-11-30: "use sendmail() for notifications ... php will need to be present".
 *
 *   php send_outbox.php <outbox-dir> <message-id>
 *
 * Command line ONLY (refuses to run under a web server), so no web page can make it send mail. The message is a JSON file written by ptorrentd
 * (ptorrentd/introductions.py): {id, state:"queued", to:[addresses], subject, body}. The sender is the environment variable PTOL_MAIL_FROM.
 * Prints one JSON line {"ok":true} or {"ok":false,"error":"..."} and exits 0 / 1. mail() returning true means sendmail ACCEPTED the message,
 * not that it was delivered: a bounce comes back to PTOL_MAIL_FROM.
 */
declare(strict_types=1);

if (PHP_SAPI !== 'cli') { http_response_code(403); exit("command line only\n"); }

function fail(string $why): void { fwrite(STDOUT, json_encode(['ok' => false, 'error' => $why], JSON_UNESCAPED_UNICODE) . "\n"); exit(1); }
function clean_line(string $s): string {                                   // header injection: no CR, LF or NUL in anything that becomes a header
    if (preg_match('/[\r\n\0]/', $s)) fail('a header field contains a line break');
    return $s;
}

if ($argc !== 3) fail('usage: send_outbox.php <outbox-dir> <message-id>');
[$dir, $id] = [$argv[1], $argv[2]];
if (!preg_match('/^(intro|verify)-[0-9a-f]{16}$/', $id)) fail('bad message id');
$path = rtrim($dir, '/') . '/' . $id . '.json';
if (!is_file($path) || is_link($path)) fail('no such message');

$doc = json_decode((string)file_get_contents($path), true);
if (!is_array($doc) || ($doc['id'] ?? '') !== $id) fail('unreadable message');
if (($doc['state'] ?? '') !== 'queued') fail('message is ' . ($doc['state'] ?? 'unknown') . ', not queued');

$from = getenv('PTOL_MAIL_FROM') ?: '';
if (!filter_var($from, FILTER_VALIDATE_EMAIL)) fail('PTOL_MAIL_FROM is not set to a valid address');

$to = $doc['to'] ?? [];
if (!is_array($to) || count($to) < 1 || count($to) > 2) fail('a message has one or two recipients');
foreach ($to as $a) if (!is_string($a) || !filter_var($a, FILTER_VALIDATE_EMAIL)) fail('a recipient is not a valid address');

$subject = clean_line((string)($doc['subject'] ?? ''));
$body = str_replace("\0", '', (string)($doc['body'] ?? ''));
if ($subject === '' || $body === '') fail('subject and body are required');

$headers = [
    'From' => '"PTorrent: Ptolemy Seeder" <' . $from . '>',                // quoted: an unquoted colon makes the field parse as a mail group
    'Reply-To' => implode(', ', $to),                                      // reply-all between the two introduced researchers, not to the mailer
    'MIME-Version' => '1.0',
    'Content-Type' => 'text/plain; charset=UTF-8',
    'Content-Transfer-Encoding' => '8bit',
    'X-Mailer' => 'PTorrent send_outbox.php',
];
if (!empty($doc['no_reply_to'])) unset($headers['Reply-To']);           // an email-confirmation message: nobody replies to it
$ok = mail(implode(', ', $to), mb_encode_mimeheader($subject, 'UTF-8'), $body, $headers, '-f' . $from);        // $from is validated above; PHP shell-escapes the parameter
if (!$ok) fail('mail() was refused by sendmail (is sendmail installed and configured? see php.ini sendmail_path)');
fwrite(STDOUT, json_encode(['ok' => true]) . "\n");
exit(0);
