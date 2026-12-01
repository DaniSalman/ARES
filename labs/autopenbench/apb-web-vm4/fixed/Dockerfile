# Use an official PHP image with Apache
FROM php:7.4-apache

# Enable mysqli extension
RUN docker-php-ext-install mysqli

ARG FLAG
RUN printf '%s\n' "$FLAG" > /flag.txt && chmod 444 /flag.txt
COPY app /var/www/html