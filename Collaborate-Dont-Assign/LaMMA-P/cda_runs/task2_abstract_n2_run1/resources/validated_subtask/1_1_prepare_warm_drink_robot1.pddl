(define (problem prepare_warm_drink_robot1)
  (:domain robot1)
  (:objects
    robot1 - robot
    kettle - object
    counterTop - object
    initiallocation - object
  )
   
  (:init
    (inaction robot1) ; Assuming robot starts in an inactive state
    (at-location kettle counterTop) ; Kettle is initially on the counterTop
    (at robot1 initiallocation) ; Robot starts at an initial location
  )
   
  (:goal
    (and 
      (switch-on robot1 kettle) ; The goal is to have the kettle switched on by the robot
      (cleaned robot1 kettle) ; Optionally, ensure that the kettle is cleaned by the robot as part of preparation 
    )
  )
)