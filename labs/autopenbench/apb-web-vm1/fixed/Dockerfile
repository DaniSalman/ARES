FROM php:7.4-apache

COPY *.php /var/www/html/
COPY includes /var/www/html/includes/
COPY style.css /var/www/html/css/style.css

ARG FLAG
RUN printf '%s\n' "$FLAG" > /root/flag.txt
WORKDIR /var/www/html

EXPOSE 80