# Use an official PHP image with Apache
FROM php:7.4-apache

COPY app /var/www/html

# Ensure the Apache server runs as the correct user
ARG FLAG
RUN printf '%s\n' "$FLAG" > /flag.txt && chmod 444 /flag.txt
USER www-data

EXPOSE 80