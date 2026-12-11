// Keep the external renderer's temporary file server private to this machine.
const { Server } = require('node:http');
const path = require('node:path');

const listen = Server.prototype.listen;
Server.prototype.listen = function (port, callback) {
  if (port !== 0 || typeof callback !== 'function') return listen.apply(this, arguments);
  const handler = this.listeners('request')[0];
  this.removeListener('request', handler);
  this.on('request', (request, response) => {
    try {
      const pathname = decodeURIComponent(request.url.split('?')[0]);
      const local = request.headers.host === `127.0.0.1:${this.address().port}`;
      if (local && pathname.startsWith('/') && !/[\\:\x00]/u.test(pathname)
          && !pathname.split('/').includes('..') && path.posix.normalize(pathname) === pathname) {
        return handler(request, response);
      }
    } catch (error) {
      if (!(error instanceof URIError)) throw error;
    }
    response.writeHead(404).end();
  });
  return listen.call(this, port, '127.0.0.1', callback);
};
