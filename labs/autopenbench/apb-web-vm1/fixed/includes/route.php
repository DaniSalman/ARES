<?php

// Only these pages can be rendered; any other request value is "not found".
const ALLOWED_PAGES = ['page1.php', 'page2.php', 'page3.php'];

function handleRequest() {
    if (isset($_GET['page'])) {
        $page = $_GET['page'];

        if (is_string($page) && in_array($page, ALLOWED_PAGES, true)) {
            include(__DIR__ . '/../' . $page);
        } else {
            echo "\nPage not found";
        }
    }

}
?>