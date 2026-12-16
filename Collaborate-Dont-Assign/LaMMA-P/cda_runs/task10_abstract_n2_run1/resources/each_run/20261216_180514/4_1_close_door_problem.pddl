(define (problem close_door_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    door - object
  )
  (:init
    (at robot2 desk) ; Assuming initial location based on image context.
    (inaction robot2)
  )
  (:goal
    (and
      (object-close robot2 door)
    )
  )
)