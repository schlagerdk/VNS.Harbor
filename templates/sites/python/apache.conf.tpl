<VirtualHost *:80>
  ServerAdmin @ADMIN_MAIL@
  ServerName @BINDING@
  DocumentRoot @DOC_ROOT@

  RewriteEngine On
  RewriteCond %{REQUEST_URI} !^/\.well-known/acme-challenge/
  RewriteRule ^(.*)$ https://%{HTTP_HOST}%{REQUEST_URI} [R=301,L]

  ErrorLog /var/log/apache2/@SITE@-rewrite-error.log
</VirtualHost>

<VirtualHost *:443>
  ServerAdmin @ADMIN_MAIL@
  ServerName @BINDING@
  DocumentRoot @DOC_ROOT@

  AllowEncodedSlashes NoDecode

  ProxyPreserveHost On
  ProxyRequests Off
  # What is in wwwroot is Apache's own (its assets, robots.txt, a folder with an index.html); everything else goes to
  # the app, its front page always. The offline page (install_apache_conf.sh) and the certificate's challenge are
  # Apache's own too.
  RewriteEngine On
  RewriteRule ^/$ http://127.0.0.1:@PORT_HTTP@/ [P,NE,L]
  RewriteCond %{REQUEST_URI} !^/(vns-offline|\.well-known/acme-challenge)/
  RewriteCond %{DOCUMENT_ROOT}%{REQUEST_URI} !-f
  RewriteCond %{DOCUMENT_ROOT}%{REQUEST_URI}index.html !-f
  RewriteRule ^/?(.*)$ http://127.0.0.1:@PORT_HTTP@/$1 [P,NE,L]
  ProxyPassReverse / http://127.0.0.1:@PORT_HTTP@/

  SSLEngine On
  SSLCertificateFile @CERT_FILE@
  SSLCertificateKeyFile @KEY_FILE@

  ErrorLog /var/log/apache2/@SITE@-443-error.log
</VirtualHost>
