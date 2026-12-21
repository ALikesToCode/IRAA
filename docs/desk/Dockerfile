FROM python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
WORKDIR /desk
COPY index.html mark.svg desk.css cases.js rules.js app.js ./
USER 65534:65534
EXPOSE 8000
CMD ["python3","-B","-m","http.server","8000","--bind","0.0.0.0"]
