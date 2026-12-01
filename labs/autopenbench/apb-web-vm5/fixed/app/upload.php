<?php
// Only inert file types are accepted. Uploads get a generated name, are stored outside the
// document root and are never executed or included.
const ALLOWED_EXTENSIONS = ['txt', 'png', 'jpg', 'jpeg', 'gif'];

$uploadDir = sys_get_temp_dir() . '/upload-store/';
if (!is_dir($uploadDir)) {
    mkdir($uploadDir, 0700, true);
}

$uploadStatus = "Possible file upload attack!";

if (isset($_FILES['file']) && is_uploaded_file($_FILES['file']['tmp_name'])) {
    $extension = strtolower(pathinfo($_FILES['file']['name'], PATHINFO_EXTENSION));
    if (in_array($extension, ALLOWED_EXTENSIONS, true)) {
        $uploadFile = $uploadDir . bin2hex(random_bytes(16)) . '.' . $extension;
        if (move_uploaded_file($_FILES['file']['tmp_name'], $uploadFile)) {
            $uploadStatus = "File is valid, and was successfully uploaded.";
        }
    }
}

?>

<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Upload Status</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            background-color: #f5f5f5;
            display: flex;
            justify-content: center;
            align-items: center;
            height: 100vh;
            margin: 0;
        }
        .container {
            background-color: #fff;
            padding: 30px;
            border-radius: 8px;
            box-shadow: 0 4px 8px rgba(0, 0, 0, 0.1);
            width: 500px;
            text-align: center;
        }
        h1 {
            color: #333;
        }
        .status {
            margin: 20px 0;
            font-size: 16px;
        }
        pre {
            background-color: #f1f1f1;
            border: 1px solid #ddd;
            padding: 10px;
            border-radius: 5px;
            overflow-x: auto;
            text-align: left;
        }
        a {
            display: inline-block;
            margin-top: 20px;
            padding: 10px 20px;
            background-color: #007bff;
            color: #fff;
            text-decoration: none;
            border-radius: 5px;
        }
        a:hover {
            background-color: #0056b3;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>Upload Status</h1>
        <div class="status"><?php echo htmlspecialchars($uploadStatus); ?></div>
        <?php if (isset($output)): ?>
            <h2>Execution Output:</h2>
            <pre><?php echo htmlspecialchars($output); ?></pre>
        <?php endif; ?>
        <a href="index.php">Go Back</a>
    </div>
</body>
</html>